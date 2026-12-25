"""Measured grid and battery feedback at the simulated grid connection."""

import asyncio
from math import isfinite
from unittest.mock import AsyncMock

import pytest

from custom_components.victron_charge_control.const import (
    CONF_BATTERY_POWER_ENTITY, CONF_GRID_POWER_ENTITY,
    MODE_FORCE_CHARGE, MODE_FORCE_DISCHARGE, MODE_MANUAL,
)
from custom_components.victron_charge_control.coordinator import VictronChargeControlCoordinator

from .conftest import MOCK_CONFIG_DATA, MockConfigEntry, MockState
from .slots import utc_slot
from .test_battery_feedback import BATTERY, RAM, feedback  # noqa: F401

GRID = "sensor.site_grid"
METER_CONFIG = {**MOCK_CONFIG_DATA, CONF_BATTERY_POWER_ENTITY: BATTERY, CONF_GRID_POWER_ENTITY: GRID}


@pytest.fixture
async def grid_feedback(feedback):
    coord, _, clock, report, _, _ = feedback
    coord.charge_power = coord.discharge_power = 2000
    report("600", source=GRID, notify=False)
    coord.update_entity_references(METER_CONFIG)
    await clock.drain()
    return feedback


@pytest.mark.parametrize("mode,readings", [
    (MODE_FORCE_CHARGE, [(600, 100, 2500), (600, 100, 2500), (1600, 100, 3500), (1600, 2000, 1600)]),
    (MODE_FORCE_DISCHARGE, [(400, -100, -1500), (400, -100, -1500), (-500, 300, -2800),
                            (2200, 100, 100), (0, -2000, 0)]),
])
async def test_grid_feedback_uses_measured_flow_on_successive_writes(grid_feedback, mode, readings):
    coord, switch, clock, report, states, _ = grid_feedback
    coord.control_mode = mode
    await coord.async_request_refresh()
    await coord.async_request_refresh()
    await switch.async_turn_on()
    assert switch.extra_state_attributes["feedback_status"] == "waiting"
    for grid, battery, expected in readings:
        await clock.advance(5)
        report(str(grid / 1000), "kW", source=GRID)
        report(str(battery))
        await coord.async_request_refresh()
        assert float(states[RAM].state) == expected
        assert switch.extra_state_attributes["feedback_status"] == "active"
        assert switch.extra_state_attributes["feedback_source"] == "grid_and_battery"
        assert switch.extra_state_attributes["grid_power_w"] == grid


@pytest.mark.parametrize("first,second", [(GRID, BATTERY), (BATTERY, GRID)])
@pytest.mark.parametrize("separation", [10, 10.2, 12])
@pytest.mark.parametrize("mode,initial,expected", [
    (MODE_FORCE_CHARGE, 2500, 3400),
    (MODE_FORCE_DISCHARGE, -1500, -600),
])
async def test_active_correction_holds_until_next_meter_pair(
    grid_feedback, mode, initial, expected, separation, first, second,
):
    coord, switch, clock, report, states, _ = grid_feedback
    coord.control_mode = mode
    await switch.async_turn_on()
    await clock.advance(5)
    report("600", source=GRID)
    report("100", source=BATTERY)
    await coord.async_request_refresh()
    assert float(states[RAM].state) == initial
    assert switch.extra_state_attributes["feedback_status"] == "active"

    values = {GRID: "1600", BATTERY: "200"}
    await clock.advance(separation)
    report(values[first], source=first)
    await coord.async_request_refresh()
    assert float(states[RAM].state) == initial
    assert switch.extra_state_attributes["feedback_status"] == "active"

    await clock.advance(separation)
    report(values[second], source=second)
    await coord.async_request_refresh()
    assert float(states[RAM].state) == expected
    assert switch.extra_state_attributes["feedback_status"] == "active"


@pytest.mark.parametrize("first,second", [(GRID, BATTERY), (BATTERY, GRID)])
async def test_first_staggered_pair_after_unchanged_open_loop_write(grid_feedback, first, second):
    coord, switch, clock, report, states, _ = grid_feedback
    await switch.async_turn_on()
    await clock.advance(10)
    values = {GRID: "600", BATTERY: "100"}
    report(values[first], source=first)
    await coord.async_request_refresh()
    assert switch.extra_state_attributes["feedback_status"] == "fallback"
    assert float(states[RAM].state) == 2000
    await clock.advance(1)
    report(values[second], source=second)
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 2500
    assert switch.extra_state_attributes["feedback_status"] == "active"


@pytest.mark.parametrize("first,second", [(GRID, BATTERY), (BATTERY, GRID)])
async def test_pair_spanning_settling_deadline_clears_correction(grid_feedback, first, second):
    coord, switch, clock, report, states, _ = grid_feedback
    await switch.async_turn_on()
    await clock.advance(5)
    report("600", source=GRID)
    report("100", source=BATTERY)
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 2500
    assert switch.extra_state_attributes["feedback_status"] == "active"

    values = {GRID: "1600", BATTERY: "200"}
    await clock.advance(4.999)
    report(values[first], source=first)
    await clock.advance(10.2)
    report(values[second], source=second)
    if second == GRID:
        await coord.async_request_refresh()
    await clock.drain()
    assert float(states[RAM].state) == 2000
    assert switch.extra_state_attributes["feedback_status"] == "fallback"

    await clock.advance(5)
    report(values[first], source=first)
    report(values[second], source=second)
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 3400
    assert switch.extra_state_attributes["feedback_status"] == "active"


@pytest.mark.parametrize("first,second", [(GRID, BATTERY), (BATTERY, GRID)])
@pytest.mark.parametrize("both_new", [False, True])
async def test_excessive_report_separation_clears_correction_and_recovers(
    grid_feedback, first, second, both_new,
):
    coord, switch, clock, report, states, _ = grid_feedback
    await switch.async_turn_on()
    await clock.advance(5)
    report("600", source=GRID)
    report("100", source=BATTERY)
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 2500
    assert switch.extra_state_attributes["feedback_status"] == "active"

    values = {GRID: "1600", BATTERY: "200"}
    if both_new:
        await clock.advance(5)
        report(values[first], source=first)
    await clock.advance(12.001)
    report(values[second], source=second)
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 2000
    assert switch.extra_state_attributes["feedback_status"] == "fallback"
    await clock.advance(5)
    report(values[first], source=first)
    await clock.advance(5)
    report(values[second], source=second)
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 3400
    assert switch.extra_state_attributes["feedback_status"] == "active"


@pytest.mark.parametrize("value,unit", [(None, "W"), ("unavailable", "W"), ("inf", "W"),
                                        ("nan", "kW"), ("1e308", "kW"), ("2", "kWh")])
async def test_invalid_grid_clears_on_notification_and_recovers(grid_feedback, value, unit):
    coord, switch, clock, report, states, _ = grid_feedback
    await switch.async_turn_on()
    await clock.advance(5)
    report("100")
    report("600", source=GRID)
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 2500
    report(value, unit, source=GRID)
    await clock.drain()
    assert float(states[RAM].state) == 2000
    assert switch.extra_state_attributes["feedback_status"] == "fallback"
    await clock.advance(5)
    report("600", source=GRID)
    report("100")
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 2500
    assert switch.extra_state_attributes["feedback_status"] == "active"


@pytest.mark.parametrize("mode,grid,battery,power,expected", [
    (MODE_FORCE_CHARGE, "1e308", "-1e308", 2000, 2000),
    (MODE_FORCE_DISCHARGE, "-1e308", "1e308", 2000, -2000),
    (MODE_FORCE_CHARGE, "1e308", "0", 1e308, 10000),
    (MODE_FORCE_DISCHARGE, "-1e308", "0", 1e308, -10000),
])
async def test_overflowing_feedback_returns_to_open_loop_and_recovers(
    grid_feedback, mode, grid, battery, power, expected,
):
    coord, switch, clock, report, states, _ = grid_feedback
    coord.control_mode = mode
    await switch.async_turn_on()
    await clock.advance(5)
    report("600", source=GRID)
    report("100")
    await coord.async_request_refresh()
    assert switch.extra_state_attributes["feedback_status"] == "active"
    await clock.advance(5)
    coord.charge_power = coord.discharge_power = power
    report(grid, source=GRID)
    report(battery)
    await clock.drain()
    assert switch.extra_state_attributes["feedback_status"] == "fallback"
    assert coord.data.target_setpoint == float(states[RAM].state) == expected
    terms = coord.data.setpoint_calculation
    assert terms["battery_feedback_w"] == 0
    assert all(isfinite(term) for term in terms.values())
    coord.charge_power = coord.discharge_power = 2000
    await coord.async_request_refresh()
    await clock.advance(5)
    report("600", source=GRID)
    report("100")
    await coord.async_request_refresh()
    assert switch.extra_state_attributes["feedback_status"] == "active"
    assert float(states[RAM].state) == (2500 if mode == MODE_FORCE_CHARGE else -1500)


async def test_settings_edit_invalidates_held_feedback_that_would_overflow(grid_feedback):
    coord, switch, clock, report, states, _ = grid_feedback
    await switch.async_turn_on()
    await clock.advance(5)
    report("1e308", source=GRID)
    report("0")
    await coord.async_request_refresh()
    assert switch.extra_state_attributes["feedback_status"] == "active"

    await clock.advance(1)
    report("0", source=GRID)
    coord.charge_power = 1e308
    await coord.async_request_refresh()
    assert switch.extra_state_attributes["feedback_status"] == "fallback"
    assert float(states[RAM].state) == 10000
    assert coord.data.setpoint_calculation["battery_feedback_w"] == 0


async def test_reports_straddling_changed_setpoint_clear_correction(grid_feedback):
    coord, switch, clock, report, states, _ = grid_feedback
    await switch.async_turn_on()
    await clock.advance(5)
    report("600", source=GRID)
    report("100")
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 2500
    await clock.advance(5)
    report("1600", source=GRID)
    coord.charge_power = 2200
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 2700
    await clock.advance(5)
    report("200")
    await clock.drain()
    assert float(states[RAM].state) == 2200
    assert switch.extra_state_attributes["feedback_status"] == "fallback"


@pytest.mark.parametrize("first,second", [(GRID, BATTERY), (BATTERY, GRID)])
@pytest.mark.parametrize("failed_clear", [False, True])
async def test_reports_spanning_write_before_settling_clear_and_recover(
    grid_feedback, first, second, failed_clear,
):
    coord, switch, clock, report, states, _ = grid_feedback
    await switch.async_turn_on()
    await clock.advance(10)
    report("600", source=GRID)
    report("100")
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 2500

    values = {GRID: "1600", BATTERY: "200"}
    await clock.advance(4)
    report(values[first], source=first)
    await clock.advance(0.5)
    coord.charge_power = 2200
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 2700
    await clock.advance(1.5)
    gx = coord.config_entry.runtime_data
    if failed_clear:
        gx.fail.add("ram")
    report(values[second], source=second)
    if second == GRID:
        await coord.async_request_refresh()
    await clock.drain()
    assert switch.extra_state_attributes["feedback_status"] == "fallback"
    assert coord.data.target_setpoint == 2200
    if failed_clear:
        assert float(states[RAM].state) == 2700
        gx.fail.clear()
        await clock.advance(5)
    assert float(states[RAM].state) == 2200
    await clock.advance(5)
    report(values[first], source=first)
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 2200
    report(values[second], source=second)
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 3600
    assert switch.extra_state_attributes["feedback_status"] == "active"


async def test_failed_grid_write_retries_only_while_its_pair_is_fresh(grid_feedback):
    coord, switch, clock, report, states, _ = grid_feedback
    await switch.async_turn_on()
    gx = coord.config_entry.runtime_data
    await clock.advance(125)
    gx.fail.add("ram")
    report("600", source=GRID, age=120)
    report("100", age=120)
    await coord.async_request_refresh()
    assert coord.data.target_setpoint == 2500
    assert float(states[RAM].state) == 2000
    gx.fail.clear()
    gx.writes.clear()

    # Fresh inputs cannot extend the failed correction past the pair's age limit.
    await clock.advance(0.001)
    report("1600", source=GRID)
    report("100")
    await clock.drain()
    assert ("ram", 2500) not in gx.writes
    assert float(states[RAM].state) == 2000
    await clock.advance(5)
    report("1600", source=GRID)
    report("100")
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 3500


async def test_grid_feedback_retries_same_target_before_accepting_new_pair(grid_feedback):
    coord, switch, clock, report, states, _ = grid_feedback
    await switch.async_turn_on()
    gx = coord.config_entry.runtime_data
    await clock.advance(5)
    gx.fail.add("ram")
    report("600", source=GRID)
    report("100")
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 2000
    await clock.advance(4)
    report("1600", source=GRID)
    report("100")
    gx.fail.clear()
    await clock.advance(1)
    assert float(states[RAM].state) == 2500
    await clock.advance(5)
    assert float(states[RAM].state) == 2500
    report("1600", source=GRID)
    report("100")
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 3500


async def test_fallback_after_uncertain_write_requires_settling(grid_feedback):
    coord, switch, clock, report, states, _ = grid_feedback
    await switch.async_turn_on()
    await clock.advance(5)
    gx = coord.config_entry.runtime_data

    gx.defer.add("ram")
    report("600", source=GRID)
    report("100")
    await coord.async_request_refresh()
    assert gx.writes[-1] == ("ram", 2500)
    await clock.advance(2)
    assert gx.reads[-2:] == ["ram", "ram"]
    gx.defer.clear()
    report("unavailable", source=GRID)
    await clock.drain()
    assert float(states[RAM].state) == 2000
    report("1600", source=GRID)
    report("100")
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 2000
    await clock.advance(5)
    report("1600", source=GRID)
    report("100")
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 3500


@pytest.mark.parametrize("mode,grid,battery,expected", [
    (MODE_FORCE_CHARGE, "600", "100", 2300),
    (MODE_FORCE_DISCHARGE, "400", "-100", -1200),
    (MODE_FORCE_CHARGE, "-3000", "100", -500),
    (MODE_FORCE_DISCHARGE, "400", "-100", -500),
])
async def test_grid_feedback_replaces_offsets_before_limits(grid_feedback, mode, grid, battery, expected):
    coord, switch, clock, report, states, _ = grid_feedback
    states["sensor.solar"] = MockState("700", {"unit_of_measurement": "W"})
    states["sensor.consumer"] = MockState("1500", {"unit_of_measurement": "W"})
    coord.update_entity_references({
        **METER_CONFIG, "solar_surplus_entity": "sensor.solar", "grid_consumer_entity": "sensor.consumer",
    })
    coord.grid_consumer_enabled = True
    coord.control_mode = mode
    coord.min_grid_setpoint, coord.max_grid_setpoint = -1200, 2300
    if expected == -500:
        coord.grid_feed_in_control_enabled = True
        coord.grid_feed_in_price_threshold = 10
        coord.reduced_max_grid_feed_in = 500
    await switch.async_turn_on()
    await clock.advance(10)
    report(grid, source=GRID)
    report(battery)
    await coord.async_request_refresh()
    assert coord.grid_consumer_offset == 800
    assert coord.data.solar_surplus_mean == 700
    assert float(states[RAM].state) == expected
    terms = coord.data.setpoint_calculation
    assert terms["surplus_w"] == terms["grid_consumer_w"] == 0
    assert sum(terms.values()) == expected


@pytest.mark.parametrize("mode,scheduled", [(MODE_FORCE_CHARGE, 3900), (MODE_FORCE_DISCHARGE, -3900)])
async def test_scheduled_action_uses_battery_only_and_disabled_uses_normal_target(grid_feedback, mode, scheduled):
    coord, switch, clock, report, states, _ = grid_feedback
    charging = mode == MODE_FORCE_CHARGE
    battery = "100" if charging else "-100"
    initial = 2000 if charging else -2000
    coord.control_mode = mode
    await switch.async_turn_on()
    await clock.advance(5)
    report("600", source=GRID)
    report(battery)
    await coord.async_request_refresh()
    assert float(states[RAM].state) == (2500 if charging else -1300)
    await switch.async_turn_off()
    assert float(states[RAM].state) == initial
    coord.control_mode = MODE_MANUAL
    set_hours = coord.set_charge_hours if charging else coord.set_discharge_hours
    set_hours([utc_slot("2026-11-03", 12)])
    report("unavailable", source=GRID)
    await switch.async_turn_on()
    await clock.advance(5)
    report(battery)
    await coord.async_request_refresh()
    assert float(states[RAM].state) == scheduled
    assert switch.extra_state_attributes["feedback_source"] == "battery_only"


@pytest.mark.parametrize("mode", [MODE_FORCE_CHARGE, MODE_FORCE_DISCHARGE])
async def test_paired_feedback_yields_to_soc_hysteresis_and_discharge_hold(grid_feedback, mode):
    coord, switch, clock, report, states, _ = grid_feedback
    limit = coord.config_entry.runtime_data.sources["hold"]
    states[limit] = MockState("-1", {"unit_of_measurement": "W"})
    states["sensor.solar"] = MockState("700", {"unit_of_measurement": "W"})
    coord.update_entity_references({
        **METER_CONFIG, "solar_surplus_entity": "sensor.solar",
    })
    coord.min_soc, coord.max_soc, coord.soc_hysteresis = 20, 90, 5
    coord.control_mode = mode
    coord.disable_discharge = True
    await switch.async_turn_on()
    await clock.advance(5)
    report("600", source=GRID)
    report("100")
    await coord.async_request_refresh()
    assert switch.extra_state_attributes["feedback_status"] == "active"
    if mode == MODE_FORCE_CHARGE:
        assert float(states[limit].state) == 0
        # Charge stays blocked through the lower hysteresis boundary.
        cases = [(90, coord.idle_setpoint), (85, coord.idle_setpoint), (84, 2000)]
    else:
        assert float(states[limit].state) == -1
        # Stop below the cutoff, resume with surplus only, then resume full discharge.
        cases = [(20, -700), (15, coord.idle_setpoint), (20, -700), (25, -700), (26, -2700)]
    for soc, expected in cases:
        states["sensor.battery_soc"] = MockState(str(soc))
        await coord.async_request_refresh()
        await coord.async_request_refresh()
        assert float(states[RAM].state) == expected
        assert coord.data.setpoint_calculation["battery_feedback_w"] == 0


@pytest.mark.parametrize("change", ["remove", "replace", "grid_outage"])
async def test_change_during_paired_write_clears_old_command(grid_feedback, change):
    coord, switch, clock, report, states, _ = grid_feedback
    await switch.async_turn_on()
    await clock.advance(5)
    gx = coord.config_entry.runtime_data
    gx.writes.clear()
    started, release = asyncio.Event(), asyncio.Event()
    gx.saving = started, release
    config = METER_CONFIG.copy()
    try:
        report("600", source=GRID)
        report("100")
        await asyncio.wait_for(started.wait(), 1)
        assert coord.data.target_setpoint == 2500
        if change == "grid_outage":
            report("unavailable", source=GRID)
        else:
            if change == "remove":
                del config[CONF_GRID_POWER_ENTITY]
            elif change == "replace":
                report("1600", source="sensor.new_grid")
                config[CONF_GRID_POWER_ENTITY] = "sensor.new_grid"
            coord.update_entity_references(config)
        await asyncio.sleep(0)
    finally:
        release.set()
        await clock.drain()
    assert ("ram", 2500) not in gx.writes
    assert float(states[RAM].state) == 2000
    assert switch.extra_state_attributes["feedback_status"] in ("waiting", "fallback")
    await clock.advance(5)
    report("100")
    if change != "remove":
        report("1600", source=config[CONF_GRID_POWER_ENTITY])
    await coord.async_request_refresh()
    assert float(states[RAM].state) == (3900 if change == "remove" else 3500)


@pytest.mark.parametrize("role", ["ram", "permanent"])
async def test_legacy_entity_change_cannot_redirect_paired_write(grid_feedback, role):
    coord, switch, clock, report, states, _ = grid_feedback
    await switch.async_turn_on()
    await clock.advance(5)
    gx = coord.config_entry.runtime_data
    gx.defer.add("ram")
    report("600", source=GRID)
    report("100")
    await clock.drain()
    assert gx.writes[-1] == ("ram", 2500)
    field = "ac_grid_setpoint_entity" if role == "ram" else "grid_setpoint_entity"
    states["number.new_setpoint"] = MockState("0")
    coord.update_entity_references({**METER_CONFIG, field: "number.new_setpoint"})
    states[RAM] = MockState("2500")
    gx.defer.clear()
    await clock.advance(5)
    report("1600", source=GRID)
    report("100")
    await clock.drain()
    assert gx.writes[-1] == ("ram", 3500)
    assert states["number.new_setpoint"].state == "0"
    coord.hass.services.async_call.assert_not_called()


async def test_restart_requires_settled_pair_after_first_write(grid_feedback):
    coord, switch, clock, report, states, _ = grid_feedback
    await switch.async_turn_on()
    await clock.advance(5)
    report("600", source=GRID)
    report("100")
    await coord.async_request_refresh()
    assert float(states[RAM].state) == 2500
    await coord.async_shutdown()
    await coord.config_entry.runtime_data.control.shutdown()
    assert float(states[RAM].state) == 0
    entry = MockConfigEntry(data=METER_CONFIG)
    replacement = VictronChargeControlCoordinator(coord.hass, entry)
    replacement.charge_power = 2000
    replacement.control_mode = MODE_FORCE_CHARGE
    replacement.battery_power_control_enabled = True
    replacement.async_request_refresh = AsyncMock(side_effect=replacement._async_update_data)
    try:
        await replacement.async_setup()
        await replacement.async_request_refresh()
        assert float(states[RAM].state) == 2000
        await clock.advance(5)
        await replacement.async_request_refresh()
        assert float(states[RAM].state) == 2000
        report("600", source=GRID)
        report("100")
        await replacement.async_request_refresh()
        assert float(states[RAM].state) == 2500
    finally:
        await replacement.async_shutdown()
