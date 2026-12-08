"""Site-meter charging limits on the Home Assistant control and actuator interfaces."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from custom_components.victron_charge_control.const import (
    CONF_BATTERY_POWER_ENTITY, CONF_GRID_POWER_ENTITY, MODE_AUTO, MODE_FORCE_CHARGE,
    MODE_FORCE_DISCHARGE, MODE_MANUAL,
)
from custom_components.victron_charge_control.switch import SWITCHES, VictronCCSwitch

from .conftest import MOCK_CONFIG_DATA, MockState
from .slots import utc_slot
from .test_battery_feedback import BATTERY, RAM, feedback  # noqa: F401

GRID = "sensor.site_grid"


@pytest.fixture
def limiter(feedback):
    coord, *_ = feedback
    desc = next(item for item in SWITCHES if item.key == "grid_import_limit_enabled")
    switch = VictronCCSwitch(coord, coord.config_entry, desc)
    switch.async_write_ha_state = MagicMock()
    return switch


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
        (3000, 5000, 3000, "active"),  # 2 kW PV arrives while 1 kW is charging.
        (5000, 5000, 3000, "active"),  # 4 kW demand, 2 kW PV and 3 kW charging.
        (6000, 5000, 2000, "limited"),
        (8000, 5000, 0, "import_limit_reached"),
        (6500, 5000, 0, "import_limit_reached"),
        (-1000, 2000, 3000, "active"),
    ]:
        await clock.advance(0.1)
        report(str(grid / 1000), "kW", source=GRID)
        await clock.drain()
        assert float(states[RAM].state) == coord.data.target_setpoint == target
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
    assert float(states[RAM].state) == 4000
    assert limiter.extra_state_attributes["limit_status"] == "active"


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


async def test_existing_force_feedback_and_grid_only_reductions(feedback, limiter):
    coord, battery_switch, clock, report, states, _ = feedback
    coord.max_grid_setpoint = 5000
    coord.update_entity_references({
        **MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID, CONF_BATTERY_POWER_ENTITY: BATTERY,
    })
    report("1000", source=GRID)
    await limiter.async_turn_on()
    await battery_switch.async_turn_on()
    await clock.advance(5)
    report("2000", source=GRID)
    report("500", source=BATTERY)
    await clock.drain()
    # 1.5 kW measured net load plus 3 kW desired battery charging.
    assert float(states[RAM].state) == 4500
    assert battery_switch.extra_state_attributes["feedback_status"] == "active"
    await clock.advance(1)
    report("6500", source=GRID)
    await clock.drain()
    assert limiter.extra_state_attributes["estimated_charge_w"] == 1500
    assert float(states[RAM].state) == 5000
    report("unavailable", source=BATTERY)
    await clock.drain()
    assert limiter.extra_state_attributes["estimated_charge_w"] == 1500
    assert battery_switch.extra_state_attributes["feedback_status"] == "fallback"


async def test_scheduled_limit_works_independently_of_battery_feedback(feedback, limiter):
    coord, battery_switch, clock, report, states, _ = feedback
    coord.control_mode = MODE_MANUAL
    coord.set_charge_hours([utc_slot("2026-11-03", 12)])
    coord.update_entity_references({
        **MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID, CONF_BATTERY_POWER_ENTITY: BATTERY,
    })
    coord.setpoint_deadband = 2000
    report("100", source=GRID)
    await battery_switch.async_turn_on()
    await limiter.async_turn_on()
    await clock.drain()
    assert float(states[RAM].state) == 3100
    assert battery_switch.extra_state_attributes["feedback_status"] == "inactive"
    await limiter.async_turn_off()
    assert float(states[RAM].state) == 3000
    assert battery_switch.extra_state_attributes["feedback_status"] == "waiting"
    await clock.advance(5)
    report("1000", source=BATTERY)
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 5000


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
    assert limiter.extra_state_attributes["estimated_charge_w"] == 0
    assert float(states[RAM].state) == 5000


@pytest.mark.parametrize("during_write,expected", [("6000", 5000), ("unknown", 0)])
async def test_meter_change_during_a_ram_write(feedback, limiter, during_write, expected):
    coord, _, clock, report, states, _ = feedback
    coord.max_grid_setpoint = 5000
    coord.update_entity_references({**MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID})
    report("4000", source=GRID)
    await limiter.async_turn_on()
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
    assert limiter.extra_state_attributes["estimated_charge_w"] == 0
    assert coord.data.desired_action == "idle"


async def test_toggling_limit_during_force_discharge_preserves_feedback(feedback, limiter):
    coord, battery_switch, clock, report, states, _ = feedback
    coord.control_mode = MODE_FORCE_DISCHARGE
    coord.discharge_power = 2000
    coord.update_entity_references({
        **MOCK_CONFIG_DATA, CONF_GRID_POWER_ENTITY: GRID, CONF_BATTERY_POWER_ENTITY: BATTERY,
    })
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
