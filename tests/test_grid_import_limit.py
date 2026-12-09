"""Site-meter charging limits on the Home Assistant control and actuator interfaces."""

import asyncio
from contextlib import contextmanager, nullcontext
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from custom_components.victron_charge_control.const import (
    CONF_GRID_POWER_ENTITY, MODE_AUTO, MODE_FORCE_CHARGE,
    MODE_FORCE_DISCHARGE, MODE_MANUAL, MODE_OFF,
)
from custom_components.victron_charge_control.coordinator import VictronChargeControlCoordinator
from custom_components.victron_charge_control.switch import SWITCHES, VictronCCSwitch

from .conftest import MOCK_CONFIG_DATA, MockConfigEntry, MockState
from .slots import utc_slot
from .test_battery_feedback import BATTERY, RAM, simulated_power_control
from .test_grid_power_feedback import GRID, METER_CONFIG


@pytest.fixture
async def feedback(mock_hass):
    async with simulated_power_control(mock_hass, MODE_OFF) as result:
        yield result


@pytest.fixture
def limiter(feedback):
    coord, *_ = feedback
    coord.control_mode = MODE_FORCE_CHARGE
    desc = next(item for item in SWITCHES if item.key == "grid_import_limit_enabled")
    switch = VictronCCSwitch(coord, coord.config_entry, desc)
    switch.async_write_ha_state = MagicMock()
    return switch


@contextmanager
def lost_ram_ack(coord):
    service = coord.hass.services.async_call
    original = service.side_effect

    async def write_then_timeout(domain, name, data, **kwargs):
        await original(domain, name, data, **kwargs)
        if data.get("entity_id") == RAM:
            raise TimeoutError

    service.side_effect = write_then_timeout
    try:
        yield
    finally:
        service.side_effect = original


async def test_requires_grid_meter_but_no_battery_sensor(feedback, limiter):
    coord, _, _, report, states, _ = feedback
    assert not limiter.is_on
    assert not limiter.available
    with pytest.raises(ServiceValidationError, match="Grid Power"):
        await limiter.async_turn_on()
    report("4000", source=GRID)
    coord.max_grid_setpoint = 5000
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    assert limiter.available
    await limiter.async_turn_on()
    assert limiter.is_on
    assert float(states[RAM].state) == 5000
    assert limiter.extra_state_attributes["estimated_charge_w"] == 1000
    await limiter.async_turn_off()
    assert float(states[RAM].state) == 3000


@pytest.mark.parametrize("mode", [MODE_AUTO, MODE_MANUAL, MODE_FORCE_CHARGE])
async def test_meter_regulates_net_target_and_estimated_charge(feedback, limiter, mode):
    coord, _, clock, report, states, _ = feedback
    coord.control_mode = mode
    coord.set_charge_hours([utc_slot("2026-11-03", 12)])
    coord.max_grid_setpoint = 5000
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    report("4000", source=GRID)
    await limiter.async_turn_on()
    await clock.drain()
    assert limiter.extra_state_attributes["estimated_charge_w"] == 1000

    for grid, target, charge, status in [
        (5000, 5000, 1000, "limited"),  # The first 1 kW charge reaches the meter.
        (3000, 5000, 3000, "active"),  # 2 kW PV arrives while 1 kW is charging.
        (5000, 5000, 3000, "active"),  # 4 kW demand, 2 kW PV and 3 kW charging.
        (6000, 5000, 2000, "limited"),
        (8000, 0, 0, "import_limit_reached"),
        (8000, 0, 0, "import_limit_reached"),  # The inverter is still responding to the pause.
        (0, 0, 0, "import_limit_reached"),  # The inverter reaches the configured idle target.
        (-6000, 2000, 3000, "active"),  # A load drop leaves 1 kW net PV before the inverter responds.
    ]:
        await clock.advance(0.1)
        report(str(grid / 1000), "kW", source=GRID)
        await clock.drain()
        assert float(states[RAM].state) == coord.data.target_setpoint == target, (
            grid, limiter.extra_state_attributes,
        )
        assert limiter.extra_state_attributes["estimated_charge_w"] == charge
        assert limiter.extra_state_attributes["limit_status"] == status
        assert coord.data.desired_action == ("idle" if charge == 0 else "charge")
        # A settings refresh seeing the same meter report must hold the allocation.
        await coord.async_request_refresh()
        assert limiter.extra_state_attributes["estimated_charge_w"] == charge
        assert sum(coord.data.setpoint_calculation.values()) == target


@pytest.mark.parametrize("mode", [MODE_FORCE_CHARGE, MODE_MANUAL])
@pytest.mark.parametrize("value,unit", [(None, "W"), ("unavailable", "W"), ("nan", "W"), ("3", "kWh")])
async def test_bad_grid_report_pauses_and_recovers(feedback, limiter, mode, value, unit):
    coord, _, clock, report, states, _ = feedback
    coord.control_mode = mode
    coord.set_charge_hours([utc_slot("2026-11-03", 12)])
    coord.max_grid_setpoint = 5000
    coord.idle_setpoint = 25
    coord.setpoint_deadband = 10000
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    report("4000", source=GRID)
    await limiter.async_turn_on()
    assert float(states[RAM].state) == 5000
    report(value, unit, source=GRID)
    await clock.drain()
    assert float(states[RAM].state) == coord.data.target_setpoint == 25
    assert limiter.extra_state_attributes["limit_status"] == "grid_meter_unavailable"
    assert coord.data.desired_action == "idle"
    assert limiter.is_on and coord.control_mode == mode
    report("1000", source=GRID)
    await clock.drain()
    # Movement toward the 25 W fallback can all be inverter response; 4 kW
    # of site demand still leaves 1 kW for charging when the meter recovers.
    assert float(states[RAM].state) == 5000
    assert limiter.extra_state_attributes["limit_status"] == "limited"
    assert limiter.extra_state_attributes["estimated_charge_w"] == 1000


async def test_stale_grid_pauses_and_identical_meter_report_resumes(feedback, limiter):
    coord, _, clock, report, states, _ = feedback
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    report("1000", source=GRID)
    await limiter.async_turn_on()
    await clock.advance(120)
    assert float(states[RAM].state) == 4000
    await clock.advance(5)
    assert float(states[RAM].state) == coord.idle_setpoint
    assert limiter.extra_state_attributes["limit_status"] == "grid_meter_unavailable"
    report("1000", source=GRID, notify=False)
    await clock.advance(5)
    assert float(states[RAM].state) == 4000


async def test_unknown_load_stays_paused_when_meter_returns_at_the_ceiling(feedback, limiter):
    coord, _, clock, report, states, _ = feedback
    coord.idle_setpoint = 25
    coord.max_grid_setpoint = 5000
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 3000
    await limiter.async_turn_on()
    assert limiter.extra_state_attributes["limit_status"] == "grid_meter_unavailable"
    await clock.advance(1)
    report("5000", source=GRID)
    await clock.drain()
    assert limiter.extra_state_attributes["limit_status"] == "import_limit_reached"
    assert coord.data.desired_action == "idle"
    assert float(states[RAM].state) == coord.idle_setpoint


@pytest.mark.parametrize("mode", [MODE_FORCE_CHARGE, MODE_MANUAL, MODE_AUTO])
async def test_charging_tracks_battery_then_limits_from_grid_alone(feedback, limiter, mode):
    coord, battery_switch, clock, report, states, _ = feedback
    coord.control_mode = mode
    coord.max_grid_setpoint = 5000
    if mode != MODE_FORCE_CHARGE:
        coord.set_charge_hours([utc_slot("2026-11-03", 12)])
    coord.update_entity_references(METER_CONFIG)
    report("1000", source=GRID)
    await limiter.async_turn_on()
    await battery_switch.async_turn_on()
    await clock.advance(5)
    report("2000", source=GRID)
    report("500", source=BATTERY)
    await clock.drain()
    # 1.5 kW measured net load plus 3 kW desired battery charging.
    assert float(states[RAM].state) == 4500
    assert battery_switch.extra_state_attributes["feedback_source"] == "grid_and_battery"
    assert battery_switch.extra_state_attributes["feedback_status"] == "active"
    await clock.advance(1)
    report("6500", source=GRID)
    await clock.drain()
    assert limiter.extra_state_attributes["estimated_charge_w"] is None
    # This range allows anything from zero to 1.5 kW of charge at the ceiling.
    assert limiter.extra_state_attributes["estimated_site_load_range_w"] == (3500, 6000)
    assert float(states[RAM].state) == 5000
    assert battery_switch.extra_state_attributes["feedback_status"] == "waiting"
    # This battery reading follows the changed 5 kW write, but the grid report preceded it.
    await clock.advance(5)
    report("3000", source=BATTERY)
    await clock.drain()
    assert float(states[RAM].state) == 5000
    assert battery_switch.extra_state_attributes["feedback_status"] == "fallback"
    report("unavailable", source=BATTERY)
    await clock.drain()
    assert limiter.extra_state_attributes["estimated_charge_w"] is None
    assert battery_switch.extra_state_attributes["feedback_status"] == "fallback"
    await clock.advance(5)
    report("5000", source=GRID)
    report("500", source=BATTERY)
    await clock.drain()
    assert float(states[RAM].state) == 5000
    assert limiter.extra_state_attributes["estimated_charge_w"] == 500
    assert battery_switch.extra_state_attributes["feedback_status"] == "active"
    assert limiter.extra_state_attributes["estimated_site_load_range_w"] is None

    # Another 600 W of site demand exhausts the last 500 W of charge allowance.
    await clock.advance(1)
    report("5600", source=GRID)
    await clock.drain()
    assert limiter.extra_state_attributes["estimated_charge_w"] == 0
    assert coord.data.desired_action == "idle"
    assert float(states[RAM].state) == coord.idle_setpoint
    assert battery_switch.extra_state_attributes["feedback_status"] == "waiting"


@pytest.fixture
async def paired_scheduled_charge(feedback, limiter):
    coord, battery_switch, clock, report, states, _ = feedback
    coord.control_mode = MODE_MANUAL
    coord.set_charge_hours([utc_slot("2026-11-03", 12)])
    coord.max_grid_setpoint = 5000
    coord.idle_setpoint = 25
    coord.setpoint_deadband = 100
    coord.update_entity_references(METER_CONFIG)
    report("1000", source=GRID)
    await limiter.async_turn_on()
    await battery_switch.async_turn_on()
    await clock.advance(5)
    report("4500", source=GRID)
    report("3000", source=BATTERY)
    await clock.drain()
    assert float(states[RAM].state) == 4500
    assert battery_switch.extra_state_attributes["feedback_source"] == "grid_and_battery"
    assert battery_switch.extra_state_attributes["feedback_status"] == "active"
    return feedback


async def test_scheduled_charge_accepts_pair_after_meter_adjustment_within_deadband(paired_scheduled_charge):
    coord, battery_switch, clock, report, states, _ = paired_scheduled_charge

    await clock.advance(6)
    report("4550", source=GRID)
    await clock.drain()
    assert coord.data.target_setpoint == 4550
    assert float(states[RAM].state) == 4500
    await clock.advance(2)
    report("1000", source=BATTERY)
    await clock.drain()
    assert float(states[RAM].state) == 5000
    assert battery_switch.extra_state_attributes["feedback_status"] == "active"


async def test_grid_outage_pauses_active_paired_scheduled_charge(paired_scheduled_charge, limiter):
    coord, battery_switch, clock, report, states, _ = paired_scheduled_charge
    await clock.advance(1)
    report("unavailable", source=GRID)
    await clock.drain()
    assert battery_switch.extra_state_attributes["power_w"] == 3000
    assert limiter.extra_state_attributes["limit_status"] == "grid_meter_unavailable"
    assert coord.data.desired_action == "idle"
    assert float(states[RAM].state) == 25


async def test_stale_battery_leaves_meter_limiting_until_the_grid_report_expires(feedback, limiter):
    coord, battery_switch, clock, report, states, _ = feedback
    coord.control_mode = MODE_MANUAL
    coord.set_charge_hours([utc_slot("2026-11-03", 12)])
    coord.max_grid_setpoint = 5000
    coord.update_entity_references(METER_CONFIG)
    report("2000", source=GRID)
    await limiter.async_turn_on()
    await battery_switch.async_turn_on()
    await clock.advance(5)
    report("3500", source=BATTERY)
    await clock.drain()
    await clock.advance(1)
    report("5000", source=GRID)
    await clock.drain()

    await clock.advance(119)
    assert float(states[RAM].state) == 4500
    assert battery_switch.extra_state_attributes["feedback_status"] == "active"
    await clock.advance(0.001)
    await coord.async_request_refresh()
    assert battery_switch.extra_state_attributes["feedback_status"] == "fallback"
    assert coord.data.desired_action == "charge"
    assert float(states[RAM].state) == 4500
    await clock.advance(1)
    await coord.async_request_refresh()
    assert limiter.extra_state_attributes["limit_status"] == "grid_meter_unavailable"
    assert float(states[RAM].state) == coord.idle_setpoint


async def test_scheduled_charge_switches_between_paired_and_battery_only_feedback(feedback, limiter):
    coord, battery_switch, clock, report, states, _ = feedback
    coord.control_mode = MODE_MANUAL
    coord.set_charge_hours([utc_slot("2026-11-03", 12)])
    coord.update_entity_references(METER_CONFIG)
    coord.setpoint_deadband = 2000
    report("100", source=GRID)
    await limiter.async_turn_on()
    await battery_switch.async_turn_on()
    await clock.drain()
    assert float(states[RAM].state) == 3100
    assert battery_switch.extra_state_attributes["feedback_status"] == "waiting"
    await clock.advance(5)
    report("1500", source=GRID)
    report("500", source=BATTERY)
    await clock.drain()
    assert float(states[RAM].state) == 4000
    await limiter.async_turn_off()
    assert float(states[RAM].state) == 3000
    assert battery_switch.extra_state_attributes["feedback_source"] == "battery_only"
    assert battery_switch.extra_state_attributes["feedback_status"] == "waiting"
    await clock.advance(5)
    report("1000", source=BATTERY)
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 5000

    await limiter.async_turn_on()
    assert battery_switch.extra_state_attributes["feedback_source"] == "grid_and_battery"
    assert battery_switch.extra_state_attributes["feedback_status"] == "waiting"
    await clock.advance(5)
    report("2000", source=GRID)
    report("500", source=BATTERY)
    await clock.drain()
    assert float(states[RAM].state) == 4500
    assert battery_switch.extra_state_attributes["feedback_status"] == "active"


async def test_disable_within_deadband_restores_legacy_target(feedback, limiter):
    coord, _, _, report, states, _ = feedback
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    coord.setpoint_deadband = 500
    report("100", source=GRID)
    await limiter.async_turn_on()
    assert float(states[RAM].state) == 3100
    await limiter.async_turn_off()
    assert float(states[RAM].state) == 3000


async def test_failed_write_does_not_spend_the_new_allocation(feedback, limiter):
    coord, _, clock, report, states, _ = feedback
    coord.max_grid_setpoint = 5000
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    report("4000", source=GRID)
    await limiter.async_turn_on()
    await clock.drain()
    assert limiter.extra_state_attributes["estimated_charge_w"] == 1000
    await clock.advance(5)
    report("5000", source=GRID)
    await clock.drain()
    successful = coord.hass.services.async_call.side_effect
    coord.hass.services.async_call.side_effect = HomeAssistantError("write rejected")
    await clock.advance(1)
    report("0", source=GRID)
    await clock.drain()
    assert coord.data.target_setpoint == 2000
    assert float(states[RAM].state) == 5000
    coord.hass.services.async_call.side_effect = successful
    await clock.advance(1)
    report("6000", source=GRID)
    await clock.drain()
    # The meter moved over the ceiling before readback resolved the failed write.
    # Release the charge override while the battery contribution is unknown.
    assert limiter.extra_state_attributes["estimated_charge_w"] == 0
    assert float(states[RAM].state) == coord.idle_setpoint


@pytest.mark.parametrize("during_write,expected,allowance", [
    ("6000", 3000, 3000), ("11000", 0, 0), ("unknown", 0, 0),
])
async def test_meter_change_during_a_ram_write(feedback, limiter, during_write, expected, allowance):
    coord, _, clock, report, states, _ = feedback
    coord.max_grid_setpoint = 5000
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    report("4000", source=GRID)
    await limiter.async_turn_on()
    await clock.drain()
    await clock.advance(5)
    report("5000", source=GRID)
    await clock.drain()
    successful = coord.hass.services.async_call.side_effect
    started, release = asyncio.Event(), asyncio.Event()

    async def delayed(domain, service, data, **kwargs):
        if data.get("entity_id") == RAM and data["value"] == 2000:
            started.set()
            await release.wait()
        await successful(domain, service, data, **kwargs)

    coord.hass.services.async_call.side_effect = delayed
    await clock.advance(1)
    report("0", source=GRID)
    await asyncio.wait_for(started.wait(), 1)
    await clock.advance(1, drain=False)
    report(during_write, source=GRID)
    release.set()
    await clock.drain()
    assert float(states[RAM].state) == coord.data.target_setpoint == expected
    # While the 2 kW write was pending, the inverter could still move to
    # the previous 5 kW target. Only movement beyond it changes site demand.
    assert limiter.extra_state_attributes["estimated_charge_w"] == allowance
    assert coord.data.desired_action == ("charge" if allowance else "idle")


async def test_toggling_limit_during_force_discharge_preserves_feedback(feedback, limiter):
    coord, battery_switch, clock, report, states, _ = feedback
    coord.control_mode = MODE_FORCE_DISCHARGE
    coord.discharge_power = 2000
    coord.update_entity_references(METER_CONFIG)
    report("400", source=GRID)
    await battery_switch.async_turn_on()
    await clock.advance(5)
    report("400", source=GRID)
    report("-100")
    await coord.async_request_refresh()
    assert float(states[RAM].state) == -1500
    await limiter.async_turn_on()
    assert float(states[RAM].state) == -1500
    assert limiter.extra_state_attributes["limit_status"] == "inactive"
    assert battery_switch.extra_state_attributes["feedback_status"] == "active"


async def test_restored_limit_and_removed_meter_pause_until_off(feedback, limiter):
    coord, _, clock, report, states, _ = feedback
    coord.max_grid_setpoint = 2000
    coord.idle_setpoint = 2500
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    with (
        patch.object(CoordinatorEntity, "async_added_to_hass", new=AsyncMock()),
        patch.object(limiter, "async_get_last_state", return_value=MockState("on")),
    ):
        await limiter.async_added_to_hass()
    report("0", source=GRID)
    await coord.async_request_refresh()
    assert limiter.is_on and limiter.extra_state_attributes["estimated_charge_w"] == 2000
    coord.update_entity_references(MOCK_CONFIG_DATA)
    await clock.drain()
    assert limiter.is_on and limiter.available
    assert coord.data.desired_action == "idle"
    assert limiter.extra_state_attributes["limit_status"] == "grid_meter_unavailable"
    assert float(states[RAM].state) == 2000  # Idle fallback is still subject to the grid ceiling.
    await limiter.async_turn_off()
    assert not limiter.is_on and not limiter.available
    assert coord.data.desired_action == "charge"


async def test_soc_protection_precedes_import_allowance(feedback, limiter):
    coord, _, _, report, states, _ = feedback
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    report("-2000", source=GRID)
    await limiter.async_turn_on()
    assert float(states[RAM].state) == 1000
    states["sensor.battery_soc"] = MockState(str(coord.max_soc))
    await coord.async_request_refresh()
    assert coord.data.desired_action == "idle"
    assert float(states[RAM].state) == coord.idle_setpoint
    assert limiter.extra_state_attributes["limit_status"] == "inactive"


@pytest.mark.parametrize("prior_mode,prior_target", [
    (MODE_FORCE_DISCHARGE, -5000), (MODE_FORCE_CHARGE, 3000),
])
async def test_enter_from_settled_force_command(feedback, limiter, prior_mode, prior_target):
    coord, _, clock, report, states, _ = feedback
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    coord.max_grid_setpoint = 5000
    coord.discharge_power = 5000
    coord.control_mode = prior_mode
    await coord.async_request_refresh()
    await clock.advance(5)
    assert float(states[RAM].state) == prior_target
    report(str(prior_target), source=GRID)
    await limiter.async_turn_on()
    coord.control_mode = MODE_FORCE_CHARGE
    await coord.async_request_refresh()
    for _ in range(4):
        assert float(states[RAM].state) == 3000
        assert limiter.extra_state_attributes["limit_status"] == "battery_contribution_unknown"
        assert limiter.extra_state_attributes["estimated_charge_w"] is None
        await clock.advance(5)
        report("3000", source=GRID)
        await clock.drain()


@pytest.mark.parametrize("demand", [0, 1000])
async def test_delayed_inverter_converges_through_ramp(feedback, limiter, demand):
    coord, _, clock, report, states, _ = feedback
    coord.max_grid_setpoint = 5000
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    report(str(demand), source=GRID)
    await limiter.async_turn_on()
    # Actual battery power lags the service by one report and slews at 500 W/report.
    battery = 0
    delayed_request = demand
    for _ in range(10):
        target = float(states[RAM].state)
        await clock.advance(6)
        battery += max(-500, min(500, delayed_request - demand - battery))
        report(str(demand + battery), source=GRID)
        await clock.drain()
        assert float(states[RAM].state) == demand + 3000
        delayed_request = target
    assert battery == 3000
    # After the response has arrived, new household demand affects the estimate.
    await clock.advance(1)
    report(str(demand + battery + 1000), source=GRID)
    await clock.drain()
    assert float(states[RAM].state) == demand + 4000


@pytest.mark.parametrize(("existing", "grid", "target", "action", "status"), [
    (3000, 3000, 3000, "charge", "battery_contribution_unknown"),
    (5000, 5000, 5000, "charge", "battery_contribution_unknown"),
    (4000, 6000, 0, "idle", "import_limit_reached"),
])
async def test_restoring_into_established_grid_only_charge(feedback, limiter, existing, grid, target, action, status):
    old, _, clock, report, states, _ = feedback
    entry = MockConfigEntry(data={**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    coord = VictronChargeControlCoordinator(old.hass, entry)
    coord.async_request_refresh = coord.async_refresh
    coord.control_mode = MODE_FORCE_CHARGE
    coord.max_grid_setpoint = 5000
    coord.action_confirm_seconds = 0
    # When existing=5000, 2 kW of net household demand and 3 kW of charging
    # give the same reading as 5 kW of demand with an idle battery.
    states[RAM] = MockState(str(existing))
    switch = VictronCCSwitch(coord, entry, limiter.entity_description)
    with (
        patch.object(CoordinatorEntity, "async_added_to_hass", new=AsyncMock()),
        patch.object(switch, "async_get_last_state", return_value=MockState("on")),
    ):
        await switch.async_added_to_hass()
    report(str(grid), source=GRID)
    await coord.async_setup()
    for _ in range(3):
        report(str(grid), source=GRID)
        await coord.async_refresh()
        assert float(states[RAM].state) == coord.data.target_setpoint == target
        assert coord.data.desired_action == action
        assert switch.extra_state_attributes["limit_status"] == status
        assert switch.extra_state_attributes["estimated_charge_w"] == (0 if action == "idle" else None)
        await clock.advance(1)
    if action == "idle":
        # A downward ramp can cross the ceiling while the prior charge is still settling.
        for reading in ("5500", "4900", "unavailable", "4500", "4000"):
            report(reading, source=GRID)
            await coord.async_refresh()
            assert float(states[RAM].state) == 0
            assert coord.data.desired_action == "idle"
            await clock.advance(1)
        # Import remaining stable away from the idle target gives a new baseline.
        report("4000", source=GRID)
        await coord.async_refresh()
        assert float(states[RAM].state) == 5000
        assert switch.extra_state_attributes["estimated_charge_w"] == 1000
    await coord.async_shutdown()


@pytest.mark.parametrize("with_battery", [False, True])
async def test_safe_meter_fluctuation_respects_deadband_until_ram_refresh(feedback, limiter, with_battery):
    coord, battery_switch, clock, report, states, _ = feedback
    coord.setpoint_deadband = 500
    coord.max_grid_setpoint = 5000
    config = METER_CONFIG if with_battery else {**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID}
    coord.update_entity_references(config)
    report("1000", source=GRID)
    await limiter.async_turn_on()
    if with_battery:
        await battery_switch.async_turn_on()
    await clock.advance(1)
    if with_battery:
        report("3000", source=BATTERY)
    report("4000", source=GRID)
    await clock.drain()
    coord.hass.services.async_call.reset_mock()
    await clock.advance(1)
    report("4001", source=GRID)
    await clock.drain()
    assert coord.data.target_setpoint == 4001
    assert coord.data.setpoint_calculation["setting_w"] == 3000
    assert coord.data.setpoint_calculation["site_load_w"] == 1001
    assert float(states[RAM].state) == 4000
    assert not any(
        call.args[2].get("entity_id") == RAM for call in coord.hass.services.async_call.await_args_list
    )
    await clock.advance(3)
    assert float(states[RAM].state) == 4001


async def test_brief_meter_outage_does_not_add_charge_to_its_own_residual_import(feedback, limiter):
    coord, _, clock, report, states, _ = feedback
    coord.max_grid_setpoint = 5000
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    report("0", source=GRID)
    await limiter.async_turn_on()
    await clock.advance(5)
    report("3000", source=GRID)
    await clock.drain()
    report("unavailable", source=GRID)
    await clock.drain()
    assert float(states[RAM].state) == coord.idle_setpoint
    await clock.advance(1)
    report("3000", source=GRID)  # The pause has not yet reached the meter.
    await clock.drain()
    assert float(states[RAM].state) == 3000


async def test_first_write_does_not_spend_its_allocation_on_an_in_flight_report(feedback, limiter):
    coord, _, clock, report, states, _ = feedback
    coord.max_grid_setpoint = 5000
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    report("0", source=GRID)
    successful = coord.hass.services.async_call.side_effect

    async def write(domain, service, data, **kwargs):
        if data.get("entity_id") == RAM and data["value"] == 3000:
            await clock.advance(1, drain=False)
            report("6000", source=GRID)  # 6 kW household load before the first active write.
        await successful(domain, service, data, **kwargs)

    coord.hass.services.async_call.side_effect = write
    await limiter.async_turn_on()
    await clock.drain()
    assert limiter.extra_state_attributes["estimated_charge_w"] == 0
    assert coord.data.desired_action == "idle"
    assert float(states[RAM].state) == coord.idle_setpoint


async def test_resuming_after_a_brief_idle_keeps_the_meter_baseline(feedback, limiter):
    coord, _, clock, report, states, _ = feedback
    coord.max_grid_setpoint = 5000
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    report("0", source=GRID)
    await limiter.async_turn_on()
    await clock.advance(5)
    report("3000", source=GRID)
    await clock.drain()
    coord.control_mode = MODE_OFF
    await coord.async_request_refresh()
    assert float(states[RAM].state) == coord.idle_setpoint
    coord.control_mode = MODE_FORCE_CHARGE
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 3000


async def test_replacing_ram_uses_its_own_existing_target(feedback, limiter):
    coord, _, clock, report, states, _ = feedback
    coord.max_grid_setpoint = 5000
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    report("0", source=GRID)
    await limiter.async_turn_on()
    assert float(states[RAM].state) == 3000
    states["number.new_ram"] = MockState("1000")
    coord.update_entity_references({
        **MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID,
        "ac_grid_setpoint_entity": "number.new_ram",
    })
    await clock.advance(1)
    report("1000", source=GRID)
    await coord.async_request_refresh()
    assert float(states["number.new_ram"].state) == 1000
    assert limiter.extra_state_attributes["estimated_charge_w"] is None
    coord.charge_power = 500
    await coord.async_request_refresh()
    assert float(states["number.new_ram"].state) == 0


async def test_extreme_finite_grid_change_does_not_poison_later_readings(feedback, limiter):
    coord, _, clock, report, states, _ = feedback
    coord.max_grid_setpoint = 5000
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    report("1e308", source=GRID)
    await limiter.async_turn_on()
    for meter in ("-1e308", "0"):
        await clock.advance(1)
        report(meter, source=GRID)
        await clock.drain()
    assert coord.data.setpoint_calculation is not None
    assert float(states[RAM].state) == 3000


async def test_suppressed_change_leaves_the_old_net_target_in_effect(feedback, limiter):
    coord, _, clock, report, states, _ = feedback
    coord.max_grid_setpoint = 5000
    coord.setpoint_deadband = 500
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    report("4000", source=GRID)
    await limiter.async_turn_on()
    for meter in ("5000", "2980"):  # Settle 1 kW charging, then observe new PV.
        await clock.advance(1)
        report(meter, source=GRID)
        await clock.drain()
    assert coord.data.target_setpoint == 4980
    assert float(states[RAM].state) == 5000
    await clock.advance(1)
    report("5010", source=GRID)
    await clock.drain()
    # The inverter reached the old 5 kW net target and site demand rose 10 W.
    # The resulting 4,990 W correction is immediate because import is over limit.
    assert limiter.extra_state_attributes["estimated_charge_w"] == 3000
    assert float(states[RAM].state) == 4990


@pytest.mark.parametrize("fresh_readback", [False, True])
async def test_over_ceiling_report_during_ramp_corrects_unsafe_ram_inside_deadband(feedback, limiter, fresh_readback):
    coord, _, clock, report, states, _ = feedback
    coord.max_grid_setpoint = 5000
    coord.setpoint_deadband = 500
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    report("4000", source=GRID)
    await limiter.async_turn_on()
    await clock.advance(1)
    report("4500", source=GRID)
    await clock.drain()
    previous_stamp = states[RAM].last_reported
    states[RAM] = MockState("5050")
    if not fresh_readback:
        states[RAM].last_reported = previous_stamp
    await clock.advance(1)
    report("5800", source=GRID)
    await clock.drain()
    assert limiter.extra_state_attributes["estimated_charge_w"] == (0 if fresh_readback else 200)
    assert float(states[RAM].state) == (coord.idle_setpoint if fresh_readback else 5000)


async def test_brief_off_before_enabling_cannot_treat_residual_export_as_pv(feedback, limiter):
    coord, _, clock, report, states, _ = feedback
    coord.max_grid_setpoint = 5000
    coord.discharge_power = 5000
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    coord.control_mode = MODE_FORCE_DISCHARGE
    await coord.async_request_refresh()
    await clock.advance(5)
    report("-5000", source=GRID)
    coord.control_mode = MODE_OFF
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 0
    await limiter.async_turn_on()
    coord.control_mode = MODE_FORCE_CHARGE
    # The unchanged pre-idle report and a subsequent lagged meter repeat
    # must both leave the new Force Charge request in the charging direction.
    for _ in range(2):
        await coord.async_request_refresh()
        assert float(states[RAM].state) == 3000
        assert limiter.extra_state_attributes["estimated_charge_w"] is None
        await clock.advance(1)
        report("-5000", source=GRID)


@pytest.mark.parametrize("interrupt", ["off", "expired_idle", "meter_outage"])
@pytest.mark.parametrize("site, idle, desired, target", [(4000, 0, 3000, 5000), (0, -500, 100, 100)])
async def test_settled_idle_preserves_net_site_load(feedback, limiter, interrupt, site, idle, desired, target):
    coord, _, clock, report, states, _ = feedback
    coord.max_grid_setpoint = 5000
    coord.idle_setpoint = idle
    coord.charge_power = desired
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    report(str(site), source=GRID)
    await limiter.async_turn_on()
    await clock.advance(5)
    report(str(target), source=GRID)
    await clock.drain()
    if interrupt != "meter_outage":
        coord.control_mode = MODE_OFF
    else:
        report("unavailable", source=GRID)
    await coord.async_request_refresh()
    assert float(states[RAM].state) == idle
    await clock.advance(6)
    if interrupt == "expired_idle":
        states[RAM] = MockState("unknown")
    report(str(idle), source=GRID)  # The inverter now supplies the house during Idle.
    await coord.async_request_refresh()
    coord.control_mode = MODE_FORCE_CHARGE
    for _ in range(3):
        await coord.async_request_refresh()
        assert float(states[RAM].state) == target
        assert limiter.extra_state_attributes["estimated_charge_w"] == target - site
        await clock.advance(5)
        report(states[RAM].state, source=GRID)


@pytest.mark.parametrize("source", ["external", "timeout"])
async def test_idle_correction_fences_conflicting_ram(feedback, limiter, source):
    coord, _, clock, report, states, _ = feedback
    coord.control_mode = MODE_OFF
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    report("0", source=GRID)
    await coord.async_request_refresh()
    await clock.advance(5)
    if source == "timeout":
        coord.discharge_power = 5000
        coord.control_mode = MODE_FORCE_DISCHARGE
        with lost_ram_ack(coord):
            await coord.async_request_refresh()
    else:
        states[RAM] = MockState("-5000")
    assert float(states[RAM].state) == -5000
    report("-5000", source=GRID)
    coord.control_mode = MODE_OFF
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 0
    await limiter.async_turn_on()
    coord.control_mode = MODE_FORCE_CHARGE
    for meter in ("-5000", "-5000", "3000", "3000"):
        await clock.advance(1)
        report(meter, source=GRID)
        await coord.async_request_refresh()
        assert float(states[RAM].state) == 3000
        assert limiter.extra_state_attributes["estimated_charge_w"] is None


async def test_unknown_ram_at_startup_cannot_seed_from_pre_zero_meter(feedback, limiter):
    old, _, clock, report, states, _ = feedback
    entry = MockConfigEntry(data={**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    coord = VictronChargeControlCoordinator(old.hass, entry)
    coord.async_request_refresh = coord.async_refresh
    states[RAM] = MockState("unknown")
    report("-5000", source=GRID)
    await coord.async_setup()
    assert float(states[RAM].state) == 0
    switch = VictronCCSwitch(coord, entry, limiter.entity_description)
    switch.async_write_ha_state = MagicMock()
    coord.control_mode = MODE_FORCE_CHARGE
    await switch.async_turn_on()
    for _ in range(3):
        assert float(states[RAM].state) == 3000
        assert switch.extra_state_attributes["limit_status"] == "battery_contribution_unknown"
        await clock.advance(1)
        report(states[RAM].state, source=GRID)
        await coord.async_refresh()
    await coord.async_shutdown()


async def test_quick_toggle_preserves_settled_load_when_ram_stays_at_legacy_target(feedback, limiter):
    coord, _, clock, report, states, _ = feedback
    coord.max_grid_setpoint = 5000
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    report("0", source=GRID)
    await limiter.async_turn_on()
    await clock.advance(5)
    report("3000", source=GRID)
    await clock.drain()
    await limiter.async_turn_off()
    assert float(states[RAM].state) == 3000
    await limiter.async_turn_on()
    for _ in range(3):
        await clock.advance(5)
        report("1000", source=GRID)  # 2 kW PV and the existing 3 kW charge.
        await clock.drain()
        assert float(states[RAM].state) == 1000
        assert limiter.extra_state_attributes["estimated_charge_w"] == 3000


@pytest.mark.parametrize(("site", "target", "allowance"), [
    (25, 3000, None),
    (4000, 5000, 1000),
    (-2000, 1000, 3000),
])
async def test_force_charge_leaves_known_positive_idle_target(feedback, limiter, site, target, allowance):
    coord, _, clock, report, states, _ = feedback
    coord.control_mode = MODE_OFF
    coord.idle_setpoint = 25
    coord.max_grid_setpoint = 5000
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    report("0", source=GRID)
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 25
    await clock.advance(5)
    report(str(site), source=GRID)
    await limiter.async_turn_on()
    coord.control_mode = MODE_FORCE_CHARGE
    for _ in range(3):
        await coord.async_request_refresh()
        assert float(states[RAM].state) == target
        assert limiter.extra_state_attributes["estimated_charge_w"] == allowance
        await clock.advance(5)
        report(states[RAM].state, source=GRID)


async def test_grid_only_charge_uses_settled_nonzero_idle_after_force_charge(feedback, limiter):
    coord, _, clock, report, states, _ = feedback
    coord.idle_setpoint = 25
    coord.max_grid_setpoint = 5000
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    report("4000", source=GRID)
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 3000
    coord.control_mode = MODE_OFF
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 25
    await limiter.async_turn_on()
    await clock.advance(5)
    report("4000", source=GRID)
    coord.control_mode = MODE_FORCE_CHARGE
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 5000
    assert limiter.extra_state_attributes["estimated_charge_w"] == 1000


async def test_idle_edit_does_not_count_an_in_flight_idle_reading_as_site_load(feedback, limiter):
    coord, _, clock, report, states, _ = feedback
    coord.control_mode = MODE_OFF
    coord.idle_setpoint = 25
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    await coord.async_request_refresh()
    await clock.advance(1)
    report("25", source=GRID)
    coord.idle_setpoint = 125
    await coord.async_request_refresh()
    await clock.advance(1)
    report("75", source=GRID)
    await limiter.async_turn_on()
    coord.control_mode = MODE_FORCE_CHARGE
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 3000
    assert limiter.extra_state_attributes["estimated_charge_w"] is None


async def test_external_ram_change_during_meter_outage_discards_old_load_estimate(feedback, limiter):
    coord, _, clock, report, states, _ = feedback
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    report("0", source=GRID)
    await limiter.async_turn_on()
    await clock.advance(5)
    report("3000", source=GRID)
    await clock.drain()
    report("unavailable", source=GRID)
    await clock.drain()
    assert float(states[RAM].state) == 0
    states[RAM] = MockState("-5000")
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 0
    await clock.advance(1)
    report("-5000", source=GRID)  # Delayed response to the external discharge.
    await clock.drain()
    assert float(states[RAM].state) == 3000
    assert limiter.extra_state_attributes["limit_status"] == "battery_contribution_unknown"


async def test_releasing_export_floor_uses_the_bounded_ram_response(feedback, limiter):
    coord, _, clock, report, states, _ = feedback
    coord.min_grid_setpoint = -3000
    coord.charge_power = 1000
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    report("-6000", source=GRID)
    await limiter.async_turn_on()
    assert float(states[RAM].state) == -3000
    for meter in ("-5000", "-3000"):
        await clock.advance(5)
        report(meter, source=GRID)
        await clock.drain()
    coord.min_grid_setpoint = -10000
    await coord.async_request_refresh()
    assert float(states[RAM].state) == -5000
    assert coord.data.setpoint_calculation["site_load_w"] == -6000


async def test_settled_force_discharge_preserves_a_known_site_load(feedback, limiter):
    coord, _, clock, report, states, _ = feedback
    coord.max_grid_setpoint = 5000
    coord.discharge_power = 5000
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    report("4000", source=GRID)
    await limiter.async_turn_on()
    for mode, target in [(MODE_FORCE_CHARGE, 5000), (MODE_FORCE_DISCHARGE, -5000), (MODE_FORCE_CHARGE, 5000)]:
        coord.control_mode = mode
        await coord.async_request_refresh()
        assert float(states[RAM].state) == target
        await clock.advance(5)
        report(str(target), source=GRID)
        await coord.async_request_refresh()
    assert limiter.extra_state_attributes["estimated_charge_w"] == 1000


@pytest.mark.parametrize("timeout", [False, True])
async def test_delayed_meter_motion_after_discharge_and_idle(feedback, limiter, timeout):
    coord, _, clock, report, states, _ = feedback
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    report("0", source=GRID)
    await limiter.async_turn_on()
    coord.control_mode = MODE_OFF
    await coord.async_request_refresh()
    await clock.advance(5)
    report("0", source=GRID)
    await coord.async_request_refresh()
    coord.discharge_power = 5000
    coord.control_mode = MODE_FORCE_DISCHARGE
    with lost_ram_ack(coord) if timeout else nullcontext():
        await coord.async_request_refresh()
    assert float(states[RAM].state) == -5000
    coord.control_mode = MODE_OFF
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 0
    await clock.advance(1)
    report("-5000", source=GRID)  # First meter change since the two opposing writes.
    coord.control_mode = MODE_FORCE_CHARGE
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 3000
    if timeout:
        assert limiter.extra_state_attributes["estimated_charge_w"] is None


async def test_failed_positive_idle_write_cannot_become_a_held_charge_command(feedback, limiter):
    coord, _, clock, report, states, _ = feedback
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    coord.control_mode = MODE_FORCE_DISCHARGE
    await coord.async_request_refresh()
    coord.idle_setpoint = 25
    coord.control_mode = MODE_OFF
    with lost_ram_ack(coord):
        await coord.async_request_refresh()
    assert float(states[RAM].state) == 25
    await clock.advance(1)
    states[RAM] = MockState("25")  # Fresh readback confirms the attempted Idle target.
    report("25", source=GRID)
    coord.control_mode = MODE_FORCE_CHARGE
    await limiter.async_turn_on()
    assert float(states[RAM].state) == 3000


async def test_failed_unchanged_keepalive_preserves_settled_load(feedback, limiter):
    coord, _, clock, report, states, _ = feedback
    coord.max_grid_setpoint = 5000
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    report("0", source=GRID)
    await limiter.async_turn_on()
    await clock.advance(1)
    report("3000", source=GRID)
    await clock.drain()
    write = coord.hass.services.async_call.side_effect
    coord.hass.services.async_call.side_effect = TimeoutError()
    await clock.advance(4)  # Both possible outcomes leave the 3 kW command in effect.
    coord.hass.services.async_call.side_effect = write
    await clock.advance(1)
    report("1000", source=GRID)
    await clock.drain()
    assert float(states[RAM].state) == 1000
    assert limiter.extra_state_attributes["estimated_charge_w"] == 3000


async def test_unrepresentable_net_load_cannot_pin_an_export_command(feedback, limiter):
    coord, _, clock, report, states, _ = feedback
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    report("-1.7e308", source=GRID)
    await limiter.async_turn_on()
    for meter in ("0", "-1.7e308", "0"):
        await clock.advance(5)
        report(meter, source=GRID)
        await clock.drain()
    assert coord.data.setpoint_calculation is not None
    assert float(states[RAM].state) == coord.charge_power


@pytest.mark.parametrize("site,initial,first,revised", [
    (0, 0, 3000, 2000),       # The delayed rising response touches the revision.
    (0, 4000, 500, 2000),     # The delayed falling response touches it from above.
    (-4000, 0, 3000, 2200),   # Crosses a signed charging target between reports.
    (-2000, 0, 3000, 2000),   # The revised charging request is a zero net target.
    (-3000, 0, 3000, 2000),   # The first charge request used the existing zero RAM target.
])
async def test_revised_charge_converges_despite_superseded_ramp(feedback, limiter, site, initial, first, revised):
    coord, _, clock, report, states, _ = feedback
    coord.max_grid_setpoint = 5000
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    coord.charge_power = initial or first
    report(str(site), source=GRID)
    await limiter.async_turn_on()
    grid = site + initial
    if initial:
        await clock.advance(5)
        report(str(grid), source=GRID)
        await clock.drain()
        coord.charge_power = first
        await coord.async_request_refresh()
    assert float(states[RAM].state) == site + first
    delayed = [grid] * 3

    async def tick():
        nonlocal grid
        delayed.append(float(states[RAM].state))
        grid += max(-500, min(500, delayed.pop(0) - grid))
        await clock.advance(5)
        report(str(grid), source=GRID)
        await clock.drain()

    for _ in range(6):
        await tick()
    assert abs(grid - (site + initial)) == 1500
    coord.charge_power = revised
    await coord.async_request_refresh()
    for _ in range(32):
        await tick()
        assert float(states[RAM].state) == coord.data.target_setpoint == site + revised
        if min(first, revised) <= grid - site <= max(first, revised):
            assert limiter.extra_state_attributes["limit_status"] == "battery_contribution_unknown"
            assert limiter.extra_state_attributes["estimated_charge_w"] is None
            assert "site_load_w" not in coord.data.setpoint_calculation
    assert grid - site == revised


@pytest.mark.parametrize("mode", [MODE_FORCE_CHARGE, MODE_MANUAL])
@pytest.mark.parametrize("idle,desired", [(25, 3000), (500, 100)])
@pytest.mark.parametrize("timeout", [False, True])
async def test_positive_idle_fallback_releases_on_first_usable_meter(feedback, limiter, mode, idle, desired, timeout):
    coord, _, clock, report, states, _ = feedback
    coord.control_mode = mode
    coord.set_charge_hours([utc_slot("2026-11-03", 12)])
    coord.charge_power = desired
    coord.idle_setpoint = idle
    coord.max_grid_setpoint = 5000
    coord.setpoint_deadband = 10000
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    report("unavailable", source=GRID)
    with lost_ram_ack(coord) if timeout else nullcontext():
        await limiter.async_turn_on()
    assert float(states[RAM].state) == coord.data.target_setpoint == idle
    assert coord.data.desired_action == "idle"
    if not timeout:
        coord.hass.services.async_call.reset_mock()
        await clock.advance(5)
        assert any(call.args[2].get("entity_id") == RAM
                   for call in coord.hass.services.async_call.await_args_list)
    for _ in range(6):
        await clock.advance(1)
        report(states[RAM].state, source=GRID)
        await clock.drain()
        assert float(states[RAM].state) == coord.data.target_setpoint == desired
        assert coord.data.desired_action == "charge"
        assert limiter.extra_state_attributes["estimated_charge_w"] is None
        await clock.advance(4)


async def test_repeated_target_cannot_confirm_which_command_arrived(feedback, limiter):
    coord, _, clock, report, states, _ = feedback
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    report("0", source=GRID)
    await limiter.async_turn_on()
    await clock.advance(1)
    report("2500", source=GRID)
    await clock.drain()
    for setting in (500, 3000):
        coord.charge_power = setting
        await coord.async_request_refresh()
        assert float(states[RAM].state) == setting
    for meter in ("3000", "2500", "2000", "2500", "3000"):
        await clock.advance(5)
        report(meter, source=GRID)
        await clock.drain()
        assert float(states[RAM].state) == 3000
    assert limiter.extra_state_attributes["estimated_charge_w"] is None


async def test_distinct_reversal_retires_earlier_response_before_settling(feedback, limiter):
    coord, _, clock, report, states, _ = feedback
    coord.setpoint_deadband = 0
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    report("0", source=GRID)
    await limiter.async_turn_on()
    await clock.advance(1)
    report("1500", source=GRID)
    await clock.drain()
    coord.charge_power = 500
    await coord.async_request_refresh()
    await clock.advance(5)
    report("1000", source=GRID)  # Only the revised target could drive this fall.
    await clock.drain()
    assert float(states[RAM].state) == 500
    await clock.advance(5)
    report("1100", source=GRID)  # A 100 W load increase while the inverter is stationary.
    await clock.drain()
    assert float(states[RAM].state) == 600
    assert limiter.extra_state_attributes["estimated_charge_w"] == 500


@pytest.mark.parametrize("in_flight", [False, True])
async def test_new_charge_edit_survives_ambiguous_report_in_same_refresh(feedback, limiter, in_flight):
    coord, _, clock, report, states, _ = feedback
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    report("0", source=GRID)
    await limiter.async_turn_on()
    await clock.advance(1)
    report("1500", source=GRID)
    await clock.drain()
    coord.charge_power = 2000
    await coord.async_request_refresh()
    await clock.advance(1)
    report("1800", source=GRID)
    await clock.drain()
    coord.charge_power = 1000
    await clock.advance(1, drain=False)
    if in_flight:
        write = coord.hass.services.async_call.side_effect

        async def report_during_write(domain, service, data, **kwargs):
            if data.get("entity_id") == RAM and data["value"] == 1000:
                report("2500", source=GRID, notify=False)
            await write(domain, service, data, **kwargs)

        coord.hass.services.async_call.side_effect = report_during_write
    else:
        report("2500", source=GRID, notify=False)
    await coord.async_request_refresh()
    for meter in ("3000", "2000", "1000"):
        await clock.advance(5)
        report(meter, source=GRID)
        await clock.drain()
        assert float(states[RAM].state) == coord.data.target_setpoint == 1000
        assert limiter.extra_state_attributes["estimated_charge_w"] is None


@pytest.mark.parametrize("demand,battery_fixed", [(0, False), (7000, False), (7000, True)])
@pytest.mark.parametrize("touch_revised_first", [False, True])
async def test_loss_of_pv_during_superseded_charge_ramp(
    feedback, limiter, demand, battery_fixed, touch_revised_first,
):
    coord, _, clock, report, states, _ = feedback
    coord.max_grid_setpoint = 5000
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    report("-4000", source=GRID)
    await limiter.async_turn_on()
    for meter in (-3500, -3000, -2500):
        await clock.advance(5)
        report(str(meter), source=GRID)
        await clock.drain()
        assert float(states[RAM].state) == -1000
    coord.charge_power = 2000
    await coord.async_request_refresh()
    assert float(states[RAM].state) == -2000
    battery = 1500
    if touch_revised_first:
        battery = 2000
        await clock.advance(5)
        report("-2000", source=GRID)
        await clock.drain()
        assert limiter.extra_state_attributes["limit_status"] == "battery_contribution_unknown"

    # PV disappears before another battery response. Even the old 3 kW request
    # cannot explain the measured import with the previously estimated 4 kW PV.
    delayed = [-1000, -2000, -2000]
    stationary_battery = battery
    falling_demand = demand
    for step in range(32):
        await clock.advance(5)
        meter = falling_demand + stationary_battery if battery_fixed else demand + battery
        report(str(meter), source=GRID)
        await clock.drain()
        target = float(states[RAM].state)
        low, high = limiter.extra_state_attributes["estimated_site_load_range_w"]
        if step == 0:
            assert (low, high) == (demand + battery - 3000, demand + battery - 1500)
            assert target == (coord.idle_setpoint if low >= 5000 else min(5000, low + 2000))
        assert low <= demand <= high
        if demand:
            assert target == coord.data.target_setpoint == coord.idle_setpoint
            # A second house with a stationary battery and falling demand
            # produces precisely the same sequence of meter reports.
            assert falling_demand + stationary_battery == demand + battery
            assert low <= falling_demand <= high
            # The first reading proves exhaustion. Falling import during the
            # idle transition does not establish that the 7 kW demand has fallen.
            assert limiter.extra_state_attributes["limit_status"] == "import_limit_reached"
            assert limiter.extra_state_attributes["estimated_charge_w"] == 0
            assert coord.data.desired_action == "idle"
        else:
            assert 0 < target <= 2000
            assert limiter.extra_state_attributes["estimated_charge_w"] is None
        falling_demand = max(-stationary_battery, falling_demand - 500) if demand else 0
        delayed.append(target)
        battery += max(-500, min(500, delayed.pop(0) - demand - battery))
    assert demand + battery == target


async def test_new_pv_moves_grid_opposite_to_both_outstanding_charge_commands(feedback, limiter):
    coord, _, clock, report, states, _ = feedback
    coord.max_grid_setpoint = 5000
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    report("0", source=GRID)
    await limiter.async_turn_on()
    for meter in ("500", "1000", "1500"):
        await clock.advance(5)
        report(meter, source=GRID)
        await clock.drain()
    coord.charge_power = 2000
    await coord.async_request_refresh()
    # With the battery anywhere from 1.5 to 3 kW, a -2.5 kW reading proves
    # at least 4 kW of net PV. A precise battery allowance is still unknown.
    await clock.advance(5)
    report("-2500", source=GRID)
    await clock.drain()
    assert float(states[RAM].state) == -2000
    assert limiter.extra_state_attributes["estimated_charge_w"] is None
    assert limiter.extra_state_attributes["estimated_site_load_range_w"] == (-5500, -4000)


@pytest.mark.parametrize("site,initial,old,ramp,temporary_site,bounded_target", [
    (-4000, 0, 3000, (-3500, -3000, -2500), 7000, 5000),
    (4000, 4000, 1000, (7500, 7000, 6500), -7000, -1000),
])
async def test_removal_of_load_or_pv_after_limited_ramp(
    feedback, limiter, site, initial, old, ramp, temporary_site, bounded_target,
):
    coord, _, clock, report, states, _ = feedback
    coord.max_grid_setpoint = 5000 if temporary_site > 0 else 10000
    coord.min_grid_setpoint = -10000 if temporary_site > 0 else -1000
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    coord.charge_power = initial or old
    report(str(site), source=GRID)
    await limiter.async_turn_on()
    if initial:
        await clock.advance(5)
        report(str(site + initial), source=GRID)
        await clock.drain()
        coord.charge_power = old
        await coord.async_request_refresh()
    for meter in ramp:
        await clock.advance(5)
        report(str(meter), source=GRID)
        await clock.drain()
        assert float(states[RAM].state) == site + old
    coord.charge_power = 2000
    await coord.async_request_refresh()
    delayed = [site + old, site + 2000, site + 2000]
    battery = ramp[-1] - site

    for demand in (temporary_site, 0):
        for step in range(32):
            await clock.advance(5)
            report(str(demand + battery), source=GRID)
            await clock.drain()
            target = float(states[RAM].state)
            low, high = limiter.extra_state_attributes["estimated_site_load_range_w"]
            assert low <= demand <= high
            if demand:
                assert target == (coord.idle_setpoint if demand > 0 else bounded_target)
                if demand > 0:
                    assert limiter.extra_state_attributes["estimated_charge_w"] == 0
            else:
                if step == 0 and temporary_site < 0:
                    # A delayed inverter move with the old load still present
                    # and an abrupt load change with stationary battery both fit.
                    assert low <= temporary_site <= high
                assert coord.data.desired_action == "charge"
                assert limiter.extra_state_attributes["limit_status"] == "battery_contribution_unknown"
                assert limiter.extra_state_attributes["estimated_charge_w"] is None
                assert target == 2000
            delayed.append(target)
            battery += max(-500, min(500, delayed.pop(0) - demand - battery))
        assert demand + battery == target

    # A subsequent site change can still prove exhaustion after the ambiguous
    # period. Published uncertainty must clear when every history agrees again.
    await clock.advance(5)
    report(str(30000 + battery), source=GRID)
    await clock.drain()
    low, _ = limiter.extra_state_attributes["estimated_site_load_range_w"]
    assert low >= coord.max_grid_setpoint
    assert float(states[RAM].state) == coord.idle_setpoint
    assert limiter.extra_state_attributes["estimated_charge_w"] == 0
    assert limiter.extra_state_attributes["limit_status"] == "import_limit_reached"


async def test_two_pending_targets_cannot_identify_load_before_the_revised_target_arrives(feedback, limiter):
    coord, _, clock, report, states, _ = feedback
    coord.max_grid_setpoint = 5000
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    report("3800", source=GRID)
    await limiter.async_turn_on()
    assert float(states[RAM].state) == 5000
    await clock.advance(5)
    report("3900", source=GRID)
    await clock.drain()
    coord.charge_power = 1000
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 4800
    await clock.advance(5)
    report("4500", source=GRID)
    await clock.drain()
    # Neither pending target has arrived. A 600 W increase in household load
    # at constant battery power leaves only 600 W of charge headroom.
    low, high = limiter.extra_state_attributes["estimated_site_load_range_w"]
    assert low <= 3800 < 4400 <= high
    assert float(states[RAM].state) == 4800
    assert limiter.extra_state_attributes["estimated_charge_w"] is None
