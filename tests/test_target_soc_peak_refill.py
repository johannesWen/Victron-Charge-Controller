"""Peak shaving and solar reserve refill through simulated HA device I/O."""

from unittest.mock import MagicMock

import pytest
from homeassistant.core import State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from custom_components.victron_charge_control.const import (
    ACTION_CHARGE,
    ACTION_DISCHARGE,
    ACTION_IDLE,
    ACTION_PV_CHARGE,
    CONF_BATTERY_POWER_ENTITY,
    CONF_GRID_CONSUMER_ENTITY,
    CONF_GRID_CONSUMPTION_ENTITY,
    CONF_MAX_DISCHARGE_POWER_ENTITY,
    CONF_SOLAR_SURPLUS_ENTITY,
    MODE_FORCE_DISCHARGE,
    MODE_MANUAL,
    MODE_OFF,
)
from custom_components.victron_charge_control.switch import SWITCHES, VictronCCSwitch

from .conftest import MockState
from .test_ram_setpoint import PERMANENT, writes
from .test_target_soc import BASE, BATTERY, GRID, RAM, SOC, SOLAR, assert_status, settle, target_control  # noqa: F401

CONSUMER = "sensor.grid_consumer"
IMPORT = "sensor.grid_import_energy"
DISCHARGE_LIMIT = "number.max_discharge_power"
QUIET_INTERVALS = (17, 59, 97, 116, 33, 79, 106, 93)  # Ten minutes, all within meter freshness.
SOLAR_CONFIG = {"soc": 32, "entities": {CONF_SOLAR_SURPLUS_ENTITY: SOLAR}}
BATTERY_CONFIG = {"entities": {CONF_BATTERY_POWER_ENTITY: BATTERY}}


async def start(control, *, limit=4000, action=ACTION_IDLE, mode=MODE_MANUAL):
    for key, value in {"min_soc": 20, "target_soc": 40, "max_soc": 90, "setpoint_deadband": 0}.items():
        await control.numbers[key].async_set_native_value(value)
    control.coord.peak_import_limit = limit
    await control.switch.async_turn_on()
    control.coord.set_hour_action(BASE.hour, action, BASE.date().isoformat())
    await control.mode.async_select_option(mode)
    await settle(control)


async def meter(control, seconds, watts, *, unit="W", notify=True):
    await control.clock.advance(seconds)
    value = watts / 1000 if unit == "kW" else watts
    previous = control.states[GRID]
    if (
        previous is not None
        and previous.state == str(value)
        and previous.attributes.get("unit_of_measurement") == unit
    ):
        previous.last_reported = dt_util.utcnow()
    else:
        control.report(value, unit, notify=notify)
    await settle(control)


async def site_load(control, seconds, demand, *, unit="W"):
    await control.clock.advance(seconds)
    # Report the site's actual flow after the last RAM command took effect.
    await meter(control, 0, demand + ram(control), unit=unit)


def ess_flow(control, demand, *, charge_limit=5000, discharge_limit=5000):
    """Model an absolute grid command, limited by the inverter's battery power."""
    battery = max(-discharge_limit, min(charge_limit, ram(control) - demand))
    return demand + battery, battery


async def report_ess(control, seconds, demand, *, unit="W"):
    await control.clock.advance(seconds)
    grid, battery = ess_flow(control, demand)
    control.report(battery, source=BATTERY, notify=False)
    await meter(control, 0, grid, unit=unit)
    return grid, battery


def switch_for(control, key):
    switch = VictronCCSwitch(control.coord, control.entry, next(desc for desc in SWITCHES if desc.key == key))
    switch.async_write_ha_state = MagicMock()
    return switch


def ram(control):
    return float(control.states[RAM].state)


def assert_command(control, watts, action=None, intervention=None, *, tolerance=0.001):
    assert ram(control) == pytest.approx(watts, abs=tolerance)
    assert control.coord.data.target_setpoint == pytest.approx(watts, abs=tolerance)
    if action is not None:
        assert control.coord.data.desired_action == action
    if intervention is not None:
        assert control.switch.extra_state_attributes["reserve_intervention"] == intervention


def assert_allowance(control, watts):
    assert control.switch.extra_state_attributes["peak_allowance_w"] == pytest.approx(watts, abs=0.001)


def report_import(control, kwh, *, source=IMPORT, last_reset=None):
    now = dt_util.utcnow()
    attributes = {"unit_of_measurement": "kWh", "device_class": "energy", "state_class": "total_increasing"}
    if last_reset is not None:
        attributes.update(state_class="total", last_reset=last_reset)
    control.states[source] = State(
        source, str(kwh), attributes,
        last_changed=now, last_updated=now, last_reported=now,
    )


async def test_peak_import_limit_defaults_to_disabled(target_control):
    control = target_control
    assert control.coord.peak_import_limit == 0
    control.report(6000)
    await start(control, limit=0)
    assert_command(control, 0, ACTION_IDLE, "none")
    assert control.switch.extra_state_attributes["peak_allowance_w"] is None


@pytest.mark.parametrize("target_control", [BATTERY_CONFIG], indirect=True)
@pytest.mark.parametrize("unit", ["W", "kW"])
async def test_fresh_quarter_shaves_immediately_and_sustains_assistance(target_control, unit):
    control = target_control
    control.report(6 if unit == "kW" else 6000, unit)
    control.report(0, source=BATTERY, notify=False)
    await start(control)
    assert ess_flow(control, 6000) == (4000, -2000)
    assert_command(control, 4000, ACTION_DISCHARGE, "peak_discharge")
    assert writes(control.coord)[-1] == 4000
    assert_allowance(control, 4000)
    assert_status(control, "ready")

    # The meter sees the household's 6 kW demand after the battery response.
    # A later identical report refreshes only last_reported, with no state-change event.
    for elapsed in (5, 11, 37, 63):
        grid, battery = await report_ess(control, elapsed, 6000, unit=unit)
        assert (grid, battery) == pytest.approx((4000, -2000), abs=60)
        assert_command(control, 4000, ACTION_DISCHARGE, "peak_discharge", tolerance=60)
    assert not writes(control.coord, PERMANENT)


@pytest.mark.parametrize("target_control", [BATTERY_CONFIG], indirect=True)
async def test_fresh_equal_grid_report_can_reveal_a_changed_load(target_control):
    control = target_control
    await control.clock.advance(180)
    control.report(6000)
    control.report(0, source=BATTERY, notify=False)
    await start(control)
    assert ess_flow(control, 6000) == (4000, -2000)
    assert await report_ess(control, 6, 6000) == (4000, -2000)
    assert_command(control, 4000, ACTION_DISCHARGE, "peak_discharge")

    first_report = control.states[GRID].last_reported
    await control.clock.advance(6)
    await settle(control)
    assert control.states[GRID].last_reported == first_report
    assert_command(control, 4000, ACTION_DISCHARGE, "peak_discharge")

    # Grid stays at 4 kW as load rises, so only battery power reveals the change.
    assert await report_ess(control, 0, 7500) == (4000, -3500)
    assert control.states[GRID].last_reported > first_report
    assert ess_flow(control, 7500) == (4500, -3000)
    await settle(control)
    assert_command(control, 4500, ACTION_DISCHARGE, "peak_discharge")


@pytest.mark.parametrize(
    ("early_watts", "late_watts", "allowance"),
    [(2000, 10_000, 8000), (-2000, 14_000, 12_000)],
    ids=["quiet-import", "export-earns-no-credit"],
)
@pytest.mark.parametrize("target_control", [{**BATTERY_CONFIG, "soc": 32}], indirect=True)
async def test_quiet_minutes_leave_only_unused_import_budget(target_control, early_watts, late_watts, allowance):
    control = target_control
    control.coord.max_grid_setpoint = 15000
    control.report(early_watts)
    await start(control)
    for elapsed in QUIET_INTERVALS:
        await meter(control, elapsed, early_watts, notify=False)
        assert control.switch.extra_state_attributes["reserve_intervention"] == "none"

    control.report(0, source=BATTERY, notify=False)
    await meter(control, 0, late_watts)
    assert_allowance(control, allowance)
    assert ess_flow(control, late_watts) == (allowance, -2000)
    assert_command(control, allowance, ACTION_DISCHARGE, "peak_discharge")
    for elapsed in (5, 45, 100, 110):
        await report_ess(control, elapsed, late_watts)
    # The previous quarter's remaining allowance must not carry across :15.
    await report_ess(control, 40, late_watts)
    assert_allowance(control, 4000)
    assert ess_flow(control, late_watts) == (late_watts - 3000, -3000)
    assert_command(control, late_watts - 3000, ACTION_DISCHARGE, "peak_discharge")


async def test_peak_command_respects_the_configured_grid_setpoint_floor(target_control):
    control = target_control
    control.coord.min_grid_setpoint = -1250
    control.report(6000)
    await start(control)
    assert_command(control, -1250, ACTION_DISCHARGE, "peak_discharge")
    assert min(writes(control.coord)) == -1250


async def test_exhausted_budget_aims_for_zero_import_until_rollover(target_control):
    control = target_control
    allowed = switch_for(control, "discharge_allowed")
    await allowed.async_turn_off()
    control.report(6000)
    await start(control)
    for elapsed in QUIET_INTERVALS:
        await meter(control, elapsed, 6000, notify=False)
    assert_allowance(control, 0)
    assert_command(control, 0, ACTION_IDLE)

    control.report(2500, notify=False)
    await allowed.async_turn_on()
    await settle(control)
    assert_command(control, -2500, ACTION_DISCHARGE, "peak_discharge")
    for elapsed in (5, 97, 111, 87):
        await site_load(control, elapsed, 2500)
    assert_allowance(control, 4000)
    assert_command(control, 0, ACTION_IDLE, "none")


async def test_charge_is_trimmed_then_reversed_under_heavier_load(target_control):
    control = target_control
    await control.clock.advance(180)
    control.report(500)
    await start(control, action=ACTION_CHARGE)
    assert_command(control, 3000, ACTION_CHARGE)

    await site_load(control, 7, 2500)
    assert_allowance(control, 4000)
    assert_command(control, 1500, ACTION_CHARGE, "peak_trim")
    await site_load(control, 7, 2500)
    assert_command(control, 1500, ACTION_CHARGE, "peak_trim")

    await site_load(control, 7, 6000)
    assert_command(control, -2000, ACTION_DISCHARGE, "peak_discharge")
    await site_load(control, 7, 6000)
    assert_command(control, -2000, ACTION_DISCHARGE, "peak_discharge")

    await site_load(control, 7, 500)
    assert_command(control, 3000, ACTION_CHARGE, "none")


@pytest.mark.parametrize("target_control", [{"soc": 32}], indirect=True)
async def test_peak_spends_reserve_down_to_min_and_respects_hysteresis(target_control):
    control = target_control
    await control.clock.advance(180)
    control.report(6000)
    await start(control)
    assert_command(control, -2000, ACTION_DISCHARGE, "peak_discharge")

    await control.clock.advance(7)
    control.report(4000, notify=False)
    control.report(20, source=SOC, notify=False)
    await control.coord.async_refresh()
    assert_command(control, 0, ACTION_IDLE, "none")
    assert writes(control.coord)[-1] == 0

    control.report(21, source=SOC, notify=False)
    await meter(control, 7, 6000)
    assert_command(control, 0, ACTION_IDLE, "none")
    control.report(23, source=SOC, notify=False)
    await meter(control, 7, 6000, notify=False)
    assert_command(control, -2000, ACTION_DISCHARGE, "peak_discharge")


@pytest.mark.parametrize(
    "target_control",
    [{"entities": {CONF_MAX_DISCHARGE_POWER_ENTITY: DISCHARGE_LIMIT}}],
    indirect=True,
)
async def test_active_disable_discharge_hold_blocks_charge_reversal(target_control):
    control = target_control
    control.report(-1, source=DISCHARGE_LIMIT, notify=False)
    hold = switch_for(control, "disable_discharge")
    await hold.async_turn_on()
    await control.clock.advance(180)
    control.report(500)
    await start(control, action=ACTION_CHARGE)
    assert writes(control.coord, DISCHARGE_LIMIT)[-1] == 0
    assert_command(control, 3000, ACTION_CHARGE)

    await site_load(control, 7, 6000)
    assert_command(control, 0)
    assert min(writes(control.coord)) == 0
    await hold.async_turn_off()
    await site_load(control, 7, 6000)
    assert writes(control.coord, DISCHARGE_LIMIT)[-1] == -1
    assert_command(control, -2000, ACTION_DISCHARGE, "peak_discharge")


@pytest.mark.parametrize("action", [ACTION_IDLE, ACTION_CHARGE], ids=["discharge", "charge"])
@pytest.mark.parametrize("problem", ["stale", "missing", "invalid"])
async def test_meter_loss_stops_active_control_and_recovery_uses_watt_limit(target_control, action, problem):
    control = target_control
    control.report(6000 if action == ACTION_IDLE else 500)
    await start(control, action=action)
    initial = -2000 if action == ACTION_IDLE else 3000
    assert_command(control, initial)
    await site_load(control, 7, 6000 if action == ACTION_IDLE else 500)
    if problem == "stale":
        await control.clock.advance(130)
    else:
        await control.clock.advance(7)
        control.report(None if problem == "missing" else "nan")
        await settle(control)
    assert_status(control, problem)
    assert_command(control, 0, ACTION_IDLE, "none")
    assert writes(control.coord)[-1] == 0
    assert control.mode.current_option == MODE_MANUAL

    await meter(control, 7, 6000 if action == ACTION_IDLE else 500)
    assert_status(control, "ready")
    assert_allowance(control, 4000)
    assert_command(control, initial)


@pytest.mark.parametrize("target_control", [{"entities": {CONF_GRID_CONSUMPTION_ENTITY: IMPORT}}], indirect=True)
@pytest.mark.parametrize(
    ("early_watts", "later_kwh", "allowance", "late_watts", "command"),
    [(None, 100.5, 6000, 8000, -2000), (None, 1, 4000, 8000, -3000), (2000, 100 + 1 / 3, 8000, 10000, -2000)],
    ids=["verified-delta", "meter-reset", "live-and-cumulative-counted-once"],
)
async def test_midquarter_uses_only_verified_import(target_control, early_watts, later_kwh, allowance, late_watts, command):
    control = target_control
    control.report(early_watts)
    report_import(control, 100)
    await start(control)
    if early_watts is None:
        await control.clock.advance(600)
    else:
        for elapsed in QUIET_INTERVALS:
            await meter(control, elapsed, early_watts, notify=False)
    report_import(control, later_kwh)
    await meter(control, 0, late_watts)
    assert_status(control, "ready")
    assert_allowance(control, allowance)
    assert_command(control, command, ACTION_DISCHARGE, "peak_discharge")


@pytest.mark.parametrize("target_control", [{"entities": {CONF_GRID_CONSUMPTION_ENTITY: IMPORT}}], indirect=True)
async def test_cumulative_reset_with_higher_total_cannot_fill_missing_live_history(target_control):
    control = target_control
    control.report(None)
    report_import(control, 0.5, last_reset="2026-11-03T11:59:00+00:00")
    await start(control)
    await control.clock.advance(600)
    report_import(control, 0.6, last_reset="2026-11-03T12:02:00+00:00")
    await meter(control, 0, 10000)
    assert_status(control, "ready")
    assert_allowance(control, 4000)


@pytest.mark.parametrize("target_control", [{"entities": {CONF_GRID_CONSUMPTION_ENTITY: IMPORT}}], indirect=True)
async def test_replacing_the_cumulative_meter_preserves_live_quarter_history(target_control):
    control = target_control
    control.report(2000)
    report_import(control, 100)
    await start(control)
    for elapsed in QUIET_INTERVALS:
        await meter(control, elapsed, 2000)
    assert_allowance(control, 8000)

    replacement = "sensor.replacement_import_energy"
    report_import(control, 500, source=replacement)
    control.coord.update_entity_references({**control.entry.data, CONF_GRID_CONSUMPTION_ENTITY: replacement})
    await meter(control, 0, 10000)
    assert_status(control, "ready")
    assert_allowance(control, 8000)


@pytest.mark.parametrize("target_control", [BATTERY_CONFIG], indirect=True)
async def test_permanent_write_failure_publishes_applied_neutral_fallback(target_control):
    control = target_control
    await control.clock.advance(180)
    control.report(6000)
    control.report(0, source=BATTERY, notify=False)
    await start(control)
    assert control.switch.extra_state_attributes["reserve_intervention"] == "peak_discharge"
    assert ram(control) != 0

    control.states[PERMANENT] = MockState("900")
    calls = control.coord.hass.services.async_call
    write = calls.side_effect
    calls.reset_mock()

    async def fail_permanent(domain, service, data, **kwargs):
        if data.get("entity_id") == PERMANENT:
            raise HomeAssistantError("Permanent setpoint write failed")
        await write(domain, service, data, **kwargs)

    calls.side_effect = fail_permanent
    await control.coord.async_refresh()
    assert writes(control.coord, PERMANENT) == [0]
    assert writes(control.coord) == [0]
    assert_command(control, 0, ACTION_IDLE, "none")


@pytest.mark.parametrize("target_control", [BATTERY_CONFIG], indirect=True)
async def test_failed_initial_reserve_write_publishes_ram_readback(target_control):
    control = target_control
    await control.clock.advance(180)
    control.report(6000)
    control.report(0, source=BATTERY, notify=False)
    calls = control.coord.hass.services.async_call
    write = calls.side_effect

    async def fail_active(domain, service, data, **kwargs):
        if data.get("entity_id") == RAM and data["value"] != 0:
            raise HomeAssistantError("Reserve setpoint write failed")
        await write(domain, service, data, **kwargs)

    calls.side_effect = fail_active
    await start(control)
    assert any(value != 0 for value in writes(control.coord))
    assert_command(control, 0, ACTION_IDLE, "none")


@pytest.mark.parametrize(
    "target_control",
    [{"entities": {CONF_SOLAR_SURPLUS_ENTITY: SOLAR, CONF_GRID_CONSUMER_ENTITY: CONSUMER}}],
    indirect=True,
)
@pytest.mark.parametrize("idle", [-400, 400])
async def test_idle_refill_uses_fresh_surplus_without_signed_offsets(target_control, idle):
    control = target_control
    control.report(4000, source=CONSUMER)
    await switch_for(control, "grid_consumer_enabled").async_turn_on()
    await switch_for(control, "charge_allowed").async_turn_off()
    await control.numbers["idle_setpoint"].async_set_native_value(idle)
    control.report(2000)
    await start(control, limit=0)
    await control.clock.advance(5)
    assert_command(control, idle + 2000, ACTION_IDLE, "none")
    assert float(control.states[PERMANENT].state) == idle

    control.coord.hass.services.async_call.reset_mock()
    control.report(32, source=SOC, notify=False)
    control.report(0, source=SOLAR, notify=False)
    await meter(control, 7, 4000)
    assert_command(control, 0, ACTION_IDLE, "none")

    control.report(2000, source=SOLAR, notify=False)
    await meter(control, 7, 2000)
    assert_command(control, 0, ACTION_PV_CHARGE, "solar_refill")
    control.report(4500, source=SOLAR, notify=False)
    await meter(control, 7, 0)
    assert_command(control, -1500, ACTION_PV_CHARGE, "solar_refill")

    control.report(2000, source=SOLAR, notify=False)
    await meter(control, 7, 2000)
    assert_command(control, 0, ACTION_PV_CHARGE, "solar_refill")
    assert max(writes(control.coord)) == 0
    control.report(40, source=SOC, notify=False)
    await control.clock.advance(7)
    assert_command(control, idle + 2000, ACTION_IDLE, "none")


@pytest.mark.parametrize("target_control", [SOLAR_CONFIG], indirect=True)
async def test_refill_continues_on_grid_loss_but_stops_on_solar_loss(target_control):
    control = target_control
    control.report(-4500)
    control.report(4500, source=SOLAR)
    await start(control)
    assert_command(control, -1500, ACTION_PV_CHARGE, "solar_refill")
    assert ess_flow(control, -4500) == (-1500, 3000)
    await control.clock.advance(7)
    control.report(None, source=GRID)
    await settle(control)
    assert_status(control, "missing")
    assert_command(control, -1500, ACTION_PV_CHARGE, "solar_refill")
    assert ess_flow(control, -4500) == (-1500, 3000)

    for unusable in (None, 0, -400, 2000):
        await control.clock.advance(7)
        control.report(unusable, source=SOLAR)
        await settle(control)
        if unusable == 2000:
            assert_command(control, 0, ACTION_PV_CHARGE, "solar_refill")
            assert ess_flow(control, -2000) == (0, 2000)
        else:
            assert_command(control, 0, ACTION_IDLE, "none")
    await control.clock.advance(130)
    assert_command(control, 0, ACTION_IDLE, "none")
    assert max(writes(control.coord)) == 0


@pytest.mark.parametrize("target_control", [SOLAR_CONFIG], indirect=True)
@pytest.mark.parametrize(
    ("mode", "action"),
    [(MODE_FORCE_DISCHARGE, ACTION_IDLE), (MODE_MANUAL, ACTION_DISCHARGE)],
    ids=["forced-discharge", "scheduled-discharge"],
)
async def test_blocked_discharge_window_does_not_refill_from_solar(target_control, mode, action):
    control = target_control
    control.report(4500, source=SOLAR)
    control.report(-4500)
    await start(control, limit=0, mode=mode, action=action)
    assert_command(control, 0, ACTION_IDLE, "none")

    control.coord.set_hour_action(BASE.hour, ACTION_IDLE, BASE.date().isoformat())
    await control.mode.async_select_option(MODE_MANUAL)
    await settle(control)
    assert_command(control, -1500, ACTION_PV_CHARGE, "solar_refill")


@pytest.mark.parametrize("target_control", [SOLAR_CONFIG], indirect=True)
async def test_pv_charge_window_retains_max_soc_hysteresis_below_target(target_control):
    control = target_control
    control.report(90, source=SOC)
    control.report(-2000)
    await start(control, action=ACTION_PV_CHARGE)
    await control.numbers["target_soc"].async_set_native_value(89)
    await settle(control)
    assert_command(control, 0, ACTION_IDLE, "none")

    control.report(88.5, source=SOC, notify=False)
    await meter(control, 7, -2000)
    assert_command(control, 0, ACTION_IDLE, "none")
    control.report(87.5, source=SOC, notify=False)
    await meter(control, 7, -2000)
    assert_command(control, 0, ACTION_PV_CHARGE, "none")


@pytest.mark.parametrize("target_control", [SOLAR_CONFIG], indirect=True)
@pytest.mark.parametrize("action", [ACTION_CHARGE, ACTION_PV_CHARGE])
async def test_explicit_charge_can_pass_target_and_stops_at_max(target_control, action):
    control = target_control
    await control.numbers["pv_charge_share"].async_set_native_value(50)
    control.report(-2000)
    await start(control, action=action)
    expected = 3000 if action == ACTION_CHARGE else -1000
    assert_command(control, expected, action, "none")

    control.report(60, source=SOC, notify=False)
    await meter(control, 7, 1000 if action == ACTION_CHARGE else -1000)
    assert_command(control, expected, action, "none")
    if action == ACTION_PV_CHARGE:
        await switch_for(control, "charge_allowed").async_turn_off()
        assert_command(control, expected, action, "none")
    else:
        allowed = switch_for(control, "charge_allowed")
        await allowed.async_turn_off()
        await settle(control)
        assert_command(control, 0, ACTION_IDLE, "none")
        await allowed.async_turn_on()
        await settle(control)
        assert_command(control, expected, action, "none")

    control.report(90, source=SOC, notify=False)
    await control.clock.advance(7)
    assert_command(control, 0, ACTION_IDLE, "none")


@pytest.mark.parametrize("target_control", [SOLAR_CONFIG], indirect=True)
@pytest.mark.parametrize("stop", ["off", "watchdog", "target-toggle"])
async def test_peak_has_priority_over_refill_and_each_stop_clears_active_ram(target_control, stop):
    control = target_control
    control.report(4500, source=SOLAR)
    control.report(6000)
    await start(control)
    assert_command(control, -2000, ACTION_DISCHARGE, "peak_discharge")

    await site_load(control, 7, 0)
    assert_command(control, -1500, ACTION_PV_CHARGE, "solar_refill")
    if stop == "off":
        await control.mode.async_select_option(MODE_OFF)
    elif stop == "watchdog":
        control.report("unavailable", source=SOC, notify=False)
    else:
        await control.switch.async_turn_off()
    await meter(control, 7, 6000)
    assert_command(control, 0, ACTION_IDLE, "none")
    assert writes(control.coord)[-1] == 0
