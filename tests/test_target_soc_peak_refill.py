"""Peak shaving and solar reserve refill through simulated HA device I/O."""

import asyncio
from datetime import timedelta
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
    CONF_PAIR_WINDOW_SECONDS,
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
FIVE_SECOND_CONFIG = {**BATTERY_CONFIG, "options": {CONF_PAIR_WINDOW_SECONDS: 5}}
THIRTY_SECOND_CONFIG = {**BATTERY_CONFIG, "options": {CONF_PAIR_WINDOW_SECONDS: 30}}


async def start(control, *, limit=4000, action=ACTION_IDLE, mode=MODE_MANUAL):
    for key, value in {"min_soc": 20, "target_soc": 40, "max_soc": 90, "setpoint_deadband": 0}.items():
        await control.numbers[key].async_set_native_value(value)
    control.coord.peak_import_limit = limit
    await control.switch.async_turn_on()
    control.coord.set_hour_action(BASE.hour, action, BASE.date().isoformat())
    await control.mode.async_select_option(mode)
    await settle(control)


async def start_midquarter(control, demand=6000, *, action=ACTION_IDLE):
    await control.clock.advance(180)
    control.report(demand)
    control.report(0, source=BATTERY, notify=False)
    await start(control, action=action)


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


async def sample_pair(control, seconds, grid, battery, *, unit="W"):
    await control.clock.advance(seconds)
    control.report(battery, source=BATTERY, notify=False)
    await meter(control, 0, grid, unit=unit)


def ess_flow(control, demand, *, charge_limit=5000, discharge_limit=5000):
    """Model an absolute grid command, limited by the inverter's battery power."""
    battery = max(-discharge_limit, min(charge_limit, ram(control) - demand))
    return demand + battery, battery


async def report_ess(control, seconds, demand, *, unit="W", discharge_limit=5000):
    await control.clock.advance(seconds)
    grid, battery = ess_flow(control, demand, discharge_limit=discharge_limit)
    await sample_pair(control, 0, grid, battery, unit=unit)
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


def assert_peak_status(control, status, reason=None):
    attributes = control.switch.extra_state_attributes
    assert attributes["peak_control_status"] == status
    assert attributes["peak_control_reason"] == reason


def report_import(control, kwh, *, source=IMPORT, last_reset=None):
    now = dt_util.utcnow()
    attributes = {"unit_of_measurement": "kWh", "device_class": "energy", "state_class": "total_increasing"}
    if last_reset is not None:
        attributes.update(state_class="total", last_reset=last_reset)
    control.states[source] = State(
        source, str(kwh), attributes,
        last_changed=now, last_updated=now, last_reported=now,
    )


def report_wrong_grid_class(control, watts):
    now = dt_util.utcnow()
    control.states[GRID] = State(
        GRID, str(watts), {"unit_of_measurement": "W", "device_class": "energy"},
        last_reported=now, last_updated=now, last_changed=now,
    )


async def test_peak_import_limit_defaults_to_disabled(target_control):
    control = target_control
    assert control.coord.peak_import_limit == 0
    control.report(6000)
    await start(control, limit=0)
    assert_command(control, 0, ACTION_IDLE, "none")
    assert control.switch.extra_state_attributes["peak_allowance_w"] is None
    assert_peak_status(control, "disabled")


@pytest.mark.parametrize("target_control", [BATTERY_CONFIG], indirect=True)
@pytest.mark.parametrize("unit", ["W", "kW"])
async def test_fresh_quarter_shaves_immediately_and_sustains_assistance(target_control, unit):
    control = target_control
    control.report(6 if unit == "kW" else 6000, unit)
    control.report(0, source=BATTERY, notify=False)
    await start(control)
    assert not switch_for(control, "battery_power_control_enabled").is_on
    assert ess_flow(control, 6000) == (4000, -2000)
    assert_command(control, 4000, ACTION_DISCHARGE, "peak_discharge")
    assert writes(control.coord)[-1] == 4000
    assert_allowance(control, 4000)
    assert_status(control, "ready")
    assert_peak_status(control, "available")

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
    await start_midquarter(control)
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


@pytest.mark.parametrize("target_control", [BATTERY_CONFIG], indirect=True)
async def test_conflicting_duplicate_battery_report_cannot_exceed_discharge_cap(target_control):
    control = target_control
    await start_midquarter(control)
    assert await report_ess(control, 7, 6000) == (4000, -2000)
    timestamp = control.states[BATTERY].last_reported

    # A conflicting payload for the accepted timestamp is not fresh evidence.
    control.report(2000, source=BATTERY, notify=False)
    assert control.states[BATTERY].last_reported == timestamp
    await settle(control)
    assert ess_flow(control, 6000)[1] >= -3000


@pytest.mark.parametrize(
    "target_control",
    [{**config, "soc": 32} for config in (FIVE_SECOND_CONFIG, BATTERY_CONFIG, THIRTY_SECOND_CONFIG)],
    indirect=True,
)
async def test_staggered_reports_during_slow_regulation_do_not_overdischarge(target_control):
    control = target_control
    control.coord.discharge_power = 500
    await control.clock.advance(180)
    control.report(5000, notify=False)
    control.report(500, source=BATTERY, notify=False)
    await start(control)
    assert_command(control, 4000, ACTION_DISCHARGE, "peak_discharge")
    control.coord.hass.services.async_call.reset_mock()

    # Demand is 4.5 kW throughout. During a slow sweep to 4 kW, battery power
    # was +490 W at +6 s. The 4010 W grid reading at +9 s needs a later battery sample.
    await control.clock.advance(9)
    control.report(490, source=BATTERY, notify=False)
    control.states[BATTERY].last_reported -= timedelta(seconds=3)
    control.report(4010, notify=False)
    await settle(control)
    assert all(value >= 4000 for value in writes(control.coord))
    assert ess_flow(control, 4500)[1] >= -500

    assert await report_ess(control, 7, 4500) == (4000, -500)
    assert_command(control, 4000, ACTION_DISCHARGE, "peak_discharge")


@pytest.mark.parametrize("target_control", [THIRTY_SECOND_CONFIG], indirect=True)
@pytest.mark.parametrize(("earlier", "offset"), [(BATTERY, 0), (GRID, 0), (BATTERY, 5)])
async def test_staggered_noisy_grid_settles_at_peak_target(target_control, earlier, offset):
    control = target_control
    await start_midquarter(control)
    control.coord.hass.services.async_call.reset_mock()
    for i in range(12):
        noise = 6 if offset == 0 else 3
        grid = 4000 + offset + (noise if i % 2 == 0 else -noise)
        if earlier == BATTERY:
            await control.clock.advance(1)
            control.report(grid - 6000, source=BATTERY)
            await settle(control)
            await meter(control, 2, grid)
        else:
            await meter(control, 1, grid)
            await control.clock.advance(2)
            control.report(grid - 6000, source=BATTERY)
            await settle(control)
        assert_peak_status(control, "available")
        assert_command(control, 4000, ACTION_DISCHARGE, "peak_discharge")
    assert all(value == 4000 for value in writes(control.coord))
    # A cached noisy pair only authorized shaving. Raising the allowance
    # above its demand interval requires a new pair before Idle can use it.
    control.coord.peak_import_limit = 7000
    await settle(control)
    assert_peak_status(control, "monitoring_only", "unpaired_reports")


@pytest.mark.parametrize("target_control", [THIRTY_SECOND_CONFIG], indirect=True)
async def test_slow_one_way_ramp_through_target_tolerance_keeps_discharge_limit(target_control):
    control = target_control
    control.coord.discharge_power = 500
    await control.clock.advance(180)
    control.report(5500, notify=False)
    control.report(500, source=BATTERY, notify=False)
    await start(control)
    assert_command(control, 4500)
    control.coord.hass.services.async_call.reset_mock()

    # Constant 5 kW demand. Even the three readings within 10 W of the command
    # are still descending. Mixing them with the earlier battery flow would
    # request more than 500 W of discharge.
    for grid, battery in [(4700, 300), (4694, -302), (4508, -400), (4505, -493), (4502, -496)]:
        await control.clock.advance(1)
        control.report(battery, source=BATTERY)
        await settle(control)
        await meter(control, 1, grid)
        assert_command(control, 4500, ACTION_DISCHARGE, "peak_discharge")
    assert all(value >= 4500 for value in writes(control.coord))

    await sample_pair(control, 1, 4500, -500)
    assert_peak_status(control, "available")
    assert_command(control, 4500, ACTION_DISCHARGE, "peak_discharge")


@pytest.mark.parametrize("target_control", [THIRTY_SECOND_CONFIG], indirect=True)
@pytest.mark.parametrize("steady_at_limit", [False, True], ids=["varying-battery", "steady-at-cap"])
async def test_noisy_peak_at_discharge_limit_keeps_each_command_safe(target_control, steady_at_limit):
    control = target_control
    control.coord.discharge_power = 500
    await control.clock.advance(180)
    initial_grid = 5500 if steady_at_limit else 4200
    control.report(initial_grid, notify=False)
    control.report(initial_grid - 5000, source=BATTERY, notify=False)
    await start(control)
    assert_command(control, 4500)
    control.coord.hass.services.async_call.reset_mock()

    previous_grid = 4490
    offsets = ([-6, 6] if steady_at_limit else [4, 6, -6]) + [6, -6] * 9
    for index, offset in enumerate(offsets):
        # The battery reading precedes the next grid report. Both meters
        # measure the same 5 kW load while ESS tracks its current command.
        grid = ram(control) + offset
        await control.clock.advance(1)
        battery = -500 if steady_at_limit and index < 2 else previous_grid - 5000
        control.report(battery, source=BATTERY)
        await settle(control)
        await meter(control, 1, grid)
        assert_peak_status(control, "available")
        assert 4500 <= ram(control) <= 4530
        previous_grid = grid
    assert all(4500 <= value <= 4530 for value in writes(control.coord))


@pytest.mark.parametrize("target_control", [THIRTY_SECOND_CONFIG], indirect=True)
@pytest.mark.parametrize("action", [ACTION_IDLE, ACTION_CHARGE])
async def test_inconclusive_noisy_pair_preserves_previous_command_during_hold(target_control, action):
    control = target_control
    control.coord.charge_power = 6000
    await control.clock.advance(180)
    control.report(4500, notify=False)
    control.report(550, source=BATTERY, notify=False)
    await start(control, action=action)
    target = 3950 if action == ACTION_IDLE else 4000
    assert_command(control, target)
    for noise in (6, -6, 6, -6, 6):
        await control.clock.advance(1)
        control.report(target + noise - 3950, source=BATTERY)
        await settle(control)
        await meter(control, 1, target + noise)
        assert_peak_status(control, "available")
        assert_command(control, target)
    await control.clock.advance(1)
    await settle(control)
    assert_peak_status(control, "monitoring_only", "unpaired_reports")


@pytest.mark.parametrize("target_control", [{**THIRTY_SECOND_CONFIG, "soc": 32}], indirect=True)
@pytest.mark.parametrize("change", ["minimum-soc", "discharge-disabled", "raised-allowance"])
async def test_policy_change_after_noisy_pair_keeps_original_exact_hold(target_control, change):
    control = target_control
    control.coord.max_grid_setpoint = 10000
    await start_midquarter(control)
    for grid in (4006, 3994):
        await control.clock.advance(1)
        control.report(grid - 6000, source=BATTERY)
        await settle(control)
        await meter(control, 1, grid)
    assert_command(control, 4000, ACTION_DISCHARGE, "peak_discharge")

    await control.clock.advance(1)
    control.coord.hass.services.async_call.reset_mock()
    if change == "minimum-soc":
        control.report(20, source=SOC)
    elif change == "discharge-disabled":
        await switch_for(control, "discharge_allowed").async_turn_off()
    else:
        control.coord.peak_import_limit = 7000
    await settle(control)
    assert_command(control, 6000, ACTION_IDLE, "none")
    assert_peak_status(control, "available")
    assert all(value == 6000 for value in writes(control.coord))
    assert ess_flow(control, 6000) == (6000, 0)

    # The first unmatched report arrived at +1 s. Accepting a bounded pair
    # at +4 s and changing policy at +5 s cannot extend that hold past +11 s.
    await control.clock.advance(5.999)
    await settle(control)
    assert_command(control, 6000)
    await control.clock.advance(0.001)
    await settle(control)
    assert_peak_status(control, "monitoring_only", "unpaired_reports")
    assert_command(control, 0)


@pytest.mark.parametrize("target_control", [THIRTY_SECOND_CONFIG], indirect=True)
@pytest.mark.parametrize("change_with_load", [False, True], ids=["later-policy-change", "same-refresh"])
async def test_noisy_update_that_excludes_old_demand_retires_its_hold(target_control, change_with_load):
    control = target_control
    await start_midquarter(control)
    readings = [(4006, 6000), (3994, 6000), (4006, 6500)]
    if not change_with_load:
        # A later range including 6 kW cannot revalidate that old acquisition.
        readings.append((3994, 6000))
    for grid, demand in readings:
        await control.clock.advance(1)
        control.report(grid - demand, source=BATTERY)
        await settle(control)
        assert_command(control, 4000, ACTION_DISCHARGE, "peak_discharge")
        if change_with_load and demand == 6500:
            control.coord.peak_import_limit = 7000
        await meter(control, 1, grid)
    control.coord.peak_import_limit = 7000
    await settle(control)
    assert_peak_status(control, "monitoring_only", "unpaired_reports")
    assert_command(control, 0)


@pytest.mark.parametrize(
    ("target_control", "discharge_limit", "interval", "skew"),
    [({**THIRTY_SECOND_CONFIG, "soc": 20}, 0, 5, 1), (THIRTY_SECOND_CONFIG, 3000, 6, 4)],
    indirect=["target_control"], ids=["minimum-soc", "saturated-inverter"],
)
async def test_silent_limited_battery_recovers_with_grid_leading_refresh(
    target_control, discharge_limit, interval, skew,
):
    control = target_control
    control.coord.max_grid_setpoint = 10000
    await start_midquarter(control)
    await meter(control, 2, ess_flow(control, 6000, discharge_limit=discharge_limit)[0] + 6)
    for i in range(1, 15):
        await control.clock.advance(interval - skew)
        if i >= 3:
            # Repeated equal-value reports update last_reported silently. The
            # next grid event sees a newer grid sample than the latest battery.
            _, battery = ess_flow(control, 6000, discharge_limit=discharge_limit)
            control.report(battery, source=BATTERY, notify=False)
        await control.clock.advance(skew)
        grid, _ = ess_flow(control, 6000, discharge_limit=discharge_limit)
        await meter(control, 0, grid + (-6 if i % 2 else 6))
        if i == 2:
            assert_peak_status(control, "monitoring_only", "unpaired_reports")
        if i >= 6:
            assert_peak_status(control, "available")
            if discharge_limit == 0:
                assert ram(control) == pytest.approx(6000, abs=12)
            else:
                assert_command(control, 4000, ACTION_DISCHARGE, "peak_discharge")


@pytest.mark.parametrize("target_control", [{**THIRTY_SECOND_CONFIG, "soc": 20}], indirect=True)
@pytest.mark.parametrize("problem", ["grid-outage", "old-battery", "over-window"])
async def test_min_soc_ignores_invalid_battery_bracket(target_control, problem):
    control = target_control
    control.coord.max_grid_setpoint = 10000
    await start_midquarter(control)
    for grid in (6006, 5994, 6006, 5994, 6006):
        await meter(control, 3, grid)
    assert_command(control, 0)

    await control.clock.advance(1)
    first_zero = dt_util.utcnow()
    control.report(0, source=BATTERY, notify=False)
    await meter(control, 2, 5994)
    if problem == "grid-outage":
        control.report("unavailable")
        await settle(control)
    await control.clock.advance(31 if problem == "over-window" else 1)
    control.report(
        0, source=BATTERY, notify=False,
        stamp=first_zero - timedelta(milliseconds=1) if problem == "old-battery" else None,
    )
    await meter(control, 1, 6006)
    assert_peak_status(control, "monitoring_only", "unpaired_reports")
    assert_command(control, 0)


@pytest.mark.parametrize("target_control", [{**THIRTY_SECOND_CONFIG, "soc": 20}], indirect=True)
async def test_min_soc_recovers_when_idle_battery_brackets_noisy_import(target_control):
    control = target_control
    control.coord.max_grid_setpoint = 10000
    await start_midquarter(control)
    for grid in (6006, 5994, 6006, 5994, 6006):
        await meter(control, 3, grid)
    assert_peak_status(control, "monitoring_only", "unpaired_reports")
    assert_command(control, 0, ACTION_IDLE, "none")

    # At Min SOC discharging is blocked, so the grid cannot reach zero. A
    # single fresh zero or a zero superseded by battery flow cannot recover.
    for battery, grid in [(0, 5994), (100, 6006), (0, 5994)]:
        await control.clock.advance(1)
        control.report(battery, source=BATTERY)
        await settle(control)
        await meter(control, 2, grid)
        assert_peak_status(control, "monitoring_only", "unpaired_reports")
        assert_command(control, 0)

    for grid in (6006, 5994, 6006, 5994, 6006):
        bracketed_import = float(control.states[GRID].state)
        await control.clock.advance(1)
        control.report(0, source=BATTERY)
        await settle(control)
        assert_peak_status(control, "available")
        assert_command(control, bracketed_import, ACTION_IDLE, "none")
        await meter(control, 2, grid)
        assert_peak_status(control, "available")


@pytest.mark.parametrize("target_control", [{**BATTERY_CONFIG, "soc": 20}], indirect=True)
async def test_staggered_reports_do_not_pulse_zero_ram_at_min_soc(target_control):
    control = target_control
    control.coord.max_grid_setpoint = 10000
    await start_midquarter(control)
    assert ess_flow(control, 6000) == (6000, 0)

    await control.clock.advance(7)
    control.coord.hass.services.async_call.reset_mock()
    # Load rises to 6100 W. The battery reports 100 W of discharge 100 ms
    # before the unchanged grid measurement arrives.
    control.report(-100, source=BATTERY)
    await control.coord.async_refresh()
    assert ess_flow(control, 6100) == (6000, -100)
    await meter(control, 0.1, 6000)
    assert_command(control, 6100)
    assert ess_flow(control, 6100) == (6100, 0)
    assert all(value >= 6000 for value in writes(control.coord))


@pytest.mark.parametrize(
    ("target_control", "reason"),
    [({}, "battery_missing"), ({"entities": {CONF_BATTERY_POWER_ENTITY: GRID}}, "shared_source")],
    indirect=["target_control"], ids=["grid-only", "aliased-battery"],
)
async def test_grid_without_independent_battery_only_monitors_allowance(target_control, reason):
    control = target_control
    control.report(6000)
    await start(control)
    assert_allowance(control, 4000)
    assert_peak_status(control, "monitoring_only", reason)
    assert_command(control, 0, ACTION_IDLE, "none")


@pytest.mark.parametrize(
    ("target_control", "window"),
    [(FIVE_SECOND_CONFIG, 5), (BATTERY_CONFIG, 10), (THIRTY_SECOND_CONFIG, 30)],
    indirect=["target_control"],
)
@pytest.mark.parametrize("earlier", [GRID, BATTERY])
@pytest.mark.parametrize("extra_ms", [0, 1], ids=["at-limit", "over-limit"])
async def test_peak_pair_at_configured_window(target_control, window, earlier, extra_ms):
    control = target_control
    await control.clock.advance(180)
    first = dt_util.utcnow() - timedelta(seconds=window, milliseconds=extra_ms)
    control.report(6000, notify=False, stamp=first if earlier == GRID else None)
    control.report(0, source=BATTERY, notify=False, stamp=first if earlier == BATTERY else None)
    await start(control)
    assert_allowance(control, 4000)
    if extra_ms == 0:
        assert_peak_status(control, "available")
        assert_command(control, 4000, ACTION_DISCHARGE, "peak_discharge")
    else:
        assert_peak_status(control, "monitoring_only", "unpaired_reports")
        assert_command(control, 0, ACTION_IDLE, "none")


@pytest.mark.parametrize("target_control", [FIVE_SECOND_CONFIG, BATTERY_CONFIG, THIRTY_SECOND_CONFIG], indirect=True)
async def test_peak_pair_hold_expires_after_ten_seconds(target_control):
    control = target_control
    await start_midquarter(control)
    assert_command(control, 4000, ACTION_DISCHARGE, "peak_discharge")

    await meter(control, 1, 6500)
    assert_peak_status(control, "available")
    assert_command(control, 4000)

    await control.clock.advance(9.999)
    await settle(control)
    assert_peak_status(control, "available")
    assert_command(control, 4000)

    await control.clock.advance(0.001)
    await settle(control)
    assert_peak_status(control, "monitoring_only", "unpaired_reports")
    assert_command(control, 0, ACTION_IDLE, "none")


@pytest.mark.parametrize("target_control", [FIVE_SECOND_CONFIG], indirect=True)
async def test_staggered_pair_across_grid_command_holds_until_both_readings_advance(target_control):
    control = target_control
    control.coord.max_grid_setpoint = 10000
    await control.clock.advance(180)
    control.report(-2000, source=BATTERY, notify=False, stamp=dt_util.utcnow() - timedelta(seconds=4))
    control.report(4000)
    await start(control)
    assert_peak_status(control, "available")
    assert_command(control, 4000, ACTION_DISCHARGE, "peak_discharge")

    # The newer battery report still predates the command. Using it with the
    # new grid reading would incorrectly raise the setpoint to 5.3 kW.
    await control.clock.advance(2)
    control.report(-1800, source=BATTERY, notify=False, stamp=dt_util.utcnow() - timedelta(seconds=3))
    await meter(control, 0, 6500)
    assert_peak_status(control, "available")
    assert_command(control, 4000)

    # Both reports now follow the command. The next two staggered updates
    # reflect 8.3 kW demand and a 3 kW discharge limit.
    await control.clock.advance(2)
    control.report(-1800, source=BATTERY)
    await settle(control)
    assert_peak_status(control, "available")
    assert_command(control, 5300, ACTION_DISCHARGE, "peak_discharge")
    await meter(control, 4, 5300)
    await control.clock.advance(2)
    control.report(-3000, source=BATTERY)
    await meter(control, 3, 5300)
    assert_peak_status(control, "available")
    assert_command(control, 5300)

    await meter(control, 2, 6500)
    assert_command(control, 5300)
    await meter(control, 12, 6500)
    assert_peak_status(control, "monitoring_only", "unpaired_reports")
    assert_command(control, 0, ACTION_IDLE, "none")
    await sample_pair(control, 7, 6000, 0)
    assert_peak_status(control, "available")
    assert_command(control, control.switch.extra_state_attributes["peak_allowance_w"], ACTION_DISCHARGE, "peak_discharge")


@pytest.mark.parametrize("target_control", [FIVE_SECOND_CONFIG, BATTERY_CONFIG, THIRTY_SECOND_CONFIG], indirect=True)
@pytest.mark.parametrize("problem", ["missing", "invalid", "stale", "unpaired", "out-of-order"])
async def test_bad_battery_telemetry_suspends_peak_control_until_fresh_pair(target_control, problem):
    control = target_control
    await start_midquarter(control)
    assert_command(control, 4000, ACTION_DISCHARGE, "peak_discharge")
    assert await report_ess(control, 7, 6000) == (4000, -2000)

    if problem == "out-of-order":
        accepted = control.states[BATTERY].last_reported
        await control.clock.advance(7)
        control.report(1000, source=BATTERY, notify=False)
        control.states[BATTERY].last_reported = accepted - timedelta(seconds=1)
        await meter(control, 0, 6000)
    elif problem in ("missing", "invalid"):
        await control.clock.advance(7)
        control.report(None if problem == "missing" else "nan", source=BATTERY, notify=False)
        await meter(control, 0, 6000)
    else:
        await meter(control, 125 if problem == "stale" else 30, 6000)
    reason = "unpaired_reports" if problem in ("unpaired", "out-of-order") else f"battery_{problem}"
    assert_peak_status(control, "monitoring_only", reason)
    assert_command(control, 0, ACTION_IDLE, "none")

    await sample_pair(control, 7, 6000, 0)
    assert_peak_status(control, "available")
    assert_command(control, 4000, ACTION_DISCHARGE, "peak_discharge")


@pytest.mark.parametrize("target_control", [BATTERY_CONFIG], indirect=True)
@pytest.mark.parametrize(("source", "good_watts"), [(GRID, 6000), (BATTERY, 0)], ids=["grid", "battery"])
async def test_buffered_power_report_from_before_outage_cannot_restore_peak(target_control, source, good_watts):
    control = target_control
    await start_midquarter(control)
    assert_command(control, 4000, ACTION_DISCHARGE, "peak_discharge")

    await control.clock.advance(7)
    invalidated_at = dt_util.utcnow()
    control.report("unavailable", source=source, notify=False)
    unaffected = BATTERY if source == GRID else GRID
    control.report(0 if unaffected == BATTERY else 6000, source=unaffected, notify=False)
    await settle(control)
    reason = "grid_missing" if source == GRID else "battery_missing"
    assert_peak_status(control, "monitoring_only", reason)
    assert_command(control, 0, ACTION_IDLE, "none")

    await control.clock.advance(1)
    for invalid_time in (invalidated_at - timedelta(seconds=2), invalidated_at + timedelta(minutes=5)):
        control.report("unavailable", source=source, notify=False)
        control.states[source].last_reported = invalid_time
        await settle(control)
    control.report(good_watts, source=source, notify=False)
    control.states[source].last_reported = invalidated_at - timedelta(seconds=1)
    await settle(control)
    assert control.coord.data.peak_control_status == "monitoring_only"
    assert_command(control, 0, ACTION_IDLE, "none")

    await sample_pair(control, 7, 6000, 0)
    assert_peak_status(control, "available")
    assert_command(control, 4000, ACTION_DISCHARGE, "peak_discharge")


@pytest.mark.parametrize("target_control", [BATTERY_CONFIG], indirect=True)
async def test_idle_load_drop_returns_to_battery_neutral_without_grid_refill(target_control):
    control = target_control
    await start_midquarter(control)
    assert await report_ess(control, 7, 6000) == (4000, -2000)

    # The old command initially draws grid power into the battery as demand drops.
    assert await report_ess(control, 7, 300) == (4000, 3700)
    assert_command(control, 300, ACTION_IDLE, "none")
    assert ess_flow(control, 300) == (300, 0)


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
    assert ess_flow(control, late_watts) == pytest.approx((allowance, -2000), abs=0.001)
    assert_command(control, allowance, ACTION_DISCHARGE, "peak_discharge")
    for elapsed in (5, 45, 100, 110):
        await report_ess(control, elapsed, late_watts)
    # The previous quarter's remaining allowance must not carry across :15.
    await report_ess(control, 40, late_watts)
    assert_allowance(control, 4000)
    assert ess_flow(control, late_watts) == (late_watts - 3000, -3000)
    assert_command(control, late_watts - 3000, ACTION_DISCHARGE, "peak_discharge")


@pytest.mark.parametrize("target_control", [BATTERY_CONFIG], indirect=True)
async def test_peak_command_respects_the_configured_grid_bound(target_control):
    control = target_control
    control.coord.max_grid_setpoint = 3500
    control.report(6000)
    control.report(0, source=BATTERY, notify=False)
    await start(control)
    assert_command(control, 3500, ACTION_DISCHARGE, "peak_discharge")
    assert ess_flow(control, 6000) == (3500, -2500)


@pytest.mark.parametrize("target_control", [BATTERY_CONFIG], indirect=True)
async def test_positive_only_ram_range_accepts_in_range_peak_target(target_control):
    control = target_control
    await control.numbers["idle_setpoint"].async_set_native_value(100)
    bounds = {"min": 100, "max": 5000}
    control.states[RAM] = MockState("100", bounds)
    calls = control.coord.hass.services.async_call
    write = calls.side_effect
    calls.reset_mock()

    async def write_bounded_ram(domain, service, data, **kwargs):
        if data.get("entity_id") == RAM:
            if not 100 <= data["value"] <= 5000:
                raise HomeAssistantError("RAM target is outside the advertised range")
            control.states[RAM] = MockState(str(data["value"]), bounds)
        else:
            await write(domain, service, data, **kwargs)

    calls.side_effect = write_bounded_ram
    control.report(6000, notify=False)
    control.report(0, source=BATTERY, notify=False)
    await start(control)
    assert_command(control, 4000, ACTION_DISCHARGE, "peak_discharge")
    assert ess_flow(control, 6000) == (4000, -2000)
    assert all(100 <= value <= 5000 for value in writes(control.coord))


@pytest.mark.parametrize(
    "target_control",
    [{"entities": {**BATTERY_CONFIG["entities"], CONF_GRID_CONSUMPTION_ENTITY: IMPORT}}],
    indirect=True,
)
@pytest.mark.parametrize("flat_counter", [False, True], ids=["live-only", "flat-counter"])
async def test_exhausted_budget_aims_for_zero_import_until_rollover(target_control, flat_counter):
    control = target_control
    allowed = switch_for(control, "discharge_allowed")
    await allowed.async_turn_off()
    control.report(6000)
    if flat_counter:
        report_import(control, 100)
    await start(control)
    for elapsed in QUIET_INTERVALS:
        await control.clock.advance(elapsed)
        if flat_counter:
            report_import(control, 100)
        await meter(control, 0, 6000, notify=False)
    assert_allowance(control, 0)
    assert_peak_status(control, "monitoring_only", "battery_missing")

    await allowed.async_turn_on()
    await sample_pair(control, 0, 2500, 0)
    assert_command(control, 0, ACTION_DISCHARGE, "peak_discharge")
    assert ess_flow(control, 2500) == pytest.approx((0, -2500), abs=0.001)
    for elapsed in (5, 97, 111, 87):
        await report_ess(control, elapsed, 2500)
    assert_allowance(control, 4000)
    assert ess_flow(control, 2500) == (2500, 0)


@pytest.mark.parametrize(
    "target_control",
    [{"entities": {**BATTERY_CONFIG["entities"], CONF_GRID_CONSUMPTION_ENTITY: IMPORT}}],
    indirect=True,
)
async def test_verified_budget_exhaustion_survives_live_meter_outage_until_rollover(target_control):
    control = target_control
    control.coord.max_grid_setpoint = 10000
    allowed = switch_for(control, "discharge_allowed")
    await allowed.async_turn_off()
    control.report(6000)
    control.report(0, source=BATTERY, notify=False)
    report_import(control, 100)
    await start(control)
    for minute in range(1, 11):
        await control.clock.advance(60)
        report_import(control, 100 + minute / 10)
        await sample_pair(control, 0, 6000, 0)
    assert_allowance(control, 0)

    await control.clock.advance(10)
    control.report(None, notify=False)
    control.states[IMPORT] = None
    await settle(control)
    assert_peak_status(control, "monitoring_only", "grid_missing")
    await allowed.async_turn_on()
    await sample_pair(control, 30, 3000, 0)
    assert_peak_status(control, "available")
    assert_allowance(control, 0)
    assert_command(control, 0, ACTION_DISCHARGE, "peak_discharge")
    assert ess_flow(control, 3000) == (0, -3000)

    for elapsed in (5, 55, 100, 99):
        await report_ess(control, elapsed, 3000)
        assert_allowance(control, 0)
    await report_ess(control, 1, 3000)
    assert_allowance(control, 4000)


@pytest.mark.parametrize("target_control", [BATTERY_CONFIG], indirect=True)
async def test_charge_is_trimmed_then_reversed_under_heavier_load(target_control):
    control = target_control
    await start_midquarter(control, demand=0, action=ACTION_CHARGE)
    assert_command(control, 3000, ACTION_CHARGE)
    assert ess_flow(control, 0) == (3000, 3000)

    await report_ess(control, 7, 2500)
    assert_allowance(control, 4000)
    assert_command(control, 3000, ACTION_CHARGE, "none")
    assert ess_flow(control, 2500) == (3000, 500)

    control.coord.peak_import_limit = 2800
    await settle(control)
    assert_command(control, 2800, ACTION_CHARGE, "peak_trim")
    assert await report_ess(control, 7, 2500) == (2800, 300)

    await report_ess(control, 7, 4800)
    assert_command(control, 2800, ACTION_DISCHARGE, "peak_discharge")
    assert await report_ess(control, 7, 4800) == (2800, -2000)
    assert_command(control, 2800, ACTION_DISCHARGE, "peak_discharge")

    control.coord.peak_import_limit = 4000
    await report_ess(control, 7, 500)
    assert ess_flow(control, 500) == (3000, 2500)
    assert_command(control, 3000, ACTION_CHARGE, "none")


@pytest.mark.parametrize("target_control", [BATTERY_CONFIG], indirect=True)
async def test_high_headroom_does_not_raise_authorized_scheduled_import(target_control):
    control = target_control
    control.report(2000)
    control.report(0, source=BATTERY, notify=False)
    await start(control, limit=0, action=ACTION_CHARGE)
    assert not switch_for(control, "battery_power_control_enabled").is_on
    assert_command(control, 3000, ACTION_CHARGE, "none")

    control.coord.peak_import_limit = 10000
    await settle(control)
    assert_allowance(control, 10000)
    assert_command(control, 3000, ACTION_CHARGE, "none")
    assert ess_flow(control, 2000) == (3000, 1000)


@pytest.mark.parametrize("target_control", [BATTERY_CONFIG], indirect=True)
async def test_charge_slot_reports_discharge_when_grid_maximum_reverses_flow(target_control):
    control = target_control
    control.coord.max_grid_setpoint = 1500
    await start_midquarter(control, demand=2000, action=ACTION_CHARGE)
    assert ess_flow(control, 2000) == (1500, -500)
    assert_command(control, 1500, ACTION_DISCHARGE)


@pytest.mark.parametrize("target_control", [{**BATTERY_CONFIG, "soc": 32}], indirect=True)
async def test_peak_spends_reserve_down_to_min_and_respects_hysteresis(target_control):
    control = target_control
    control.coord.max_grid_setpoint = 10000
    await start_midquarter(control)
    assert_command(control, 4000, ACTION_DISCHARGE, "peak_discharge")

    await control.clock.advance(7)
    control.report(4000, notify=False)
    control.report(-2000, source=BATTERY, notify=False)
    control.report(20, source=SOC, notify=False)
    await control.coord.async_refresh()
    assert ess_flow(control, 6000) == (6000, 0)
    assert writes(control.coord)[-1] == 6000

    control.report(21, source=SOC, notify=False)
    assert await report_ess(control, 7, 6000) == (6000, 0)
    control.report(23, source=SOC, notify=False)
    await report_ess(control, 7, 6000)
    assert_command(control, 4000, ACTION_DISCHARGE, "peak_discharge")


@pytest.mark.parametrize(
    "target_control",
    [{"entities": {**BATTERY_CONFIG["entities"], CONF_MAX_DISCHARGE_POWER_ENTITY: DISCHARGE_LIMIT}}],
    indirect=True,
)
async def test_active_disable_discharge_hold_blocks_charge_reversal(target_control):
    control = target_control
    control.coord.max_grid_setpoint = 10000
    control.report(-1, source=DISCHARGE_LIMIT, notify=False)
    hold = switch_for(control, "disable_discharge")
    await hold.async_turn_on()
    await start_midquarter(control, demand=0, action=ACTION_CHARGE)
    assert writes(control.coord, DISCHARGE_LIMIT)[-1] == 0
    assert_command(control, 3000, ACTION_CHARGE)

    assert await report_ess(control, 7, 6000, discharge_limit=0) == (6000, 0)
    assert ess_flow(control, 6000) == (6000, 0)
    await hold.async_turn_off()
    await report_ess(control, 7, 6000)
    assert writes(control.coord, DISCHARGE_LIMIT)[-1] == -1
    assert_command(control, 4000, ACTION_DISCHARGE, "peak_discharge")
    assert ess_flow(control, 6000) == (4000, -2000)


@pytest.mark.parametrize("action", [ACTION_IDLE, ACTION_CHARGE], ids=["discharge", "charge"])
@pytest.mark.parametrize("problem", ["stale", "missing", "invalid"])
@pytest.mark.parametrize("target_control", [BATTERY_CONFIG], indirect=True)
async def test_meter_loss_stops_active_control_and_recovery_uses_watt_limit(target_control, action, problem):
    control = target_control
    demand = 6000 if action == ACTION_IDLE else 500
    control.report(demand)
    control.report(0, source=BATTERY, notify=False)
    await start(control, action=action)
    initial = 4000 if action == ACTION_IDLE else 3000
    assert_command(control, initial)
    await report_ess(control, 7, demand)
    if problem == "stale":
        await control.clock.advance(130)
    else:
        await control.clock.advance(7)
        control.report(None if problem == "missing" else "nan")
        await settle(control)
    assert_status(control, problem)
    assert_command(control, 0, ACTION_IDLE, "none")
    assert_peak_status(control, "monitoring_only", f"grid_{problem}")
    assert writes(control.coord)[-1] == 0
    assert control.mode.current_option == MODE_MANUAL

    await sample_pair(control, 7, demand, 0)
    assert_status(control, "ready")
    assert_allowance(control, 4000)
    assert_command(control, initial)


@pytest.mark.parametrize("target_control", [BATTERY_CONFIG], indirect=True)
@pytest.mark.parametrize("bad_report", ["invalid_class", "out-of-order"])
async def test_rejected_grid_report_does_not_restart_uncapped_charge(target_control, bad_report):
    control = target_control
    control.coord.charge_power = 5000
    await start_midquarter(control, demand=4000, action=ACTION_CHARGE)
    assert_command(control, 4000)
    assert await report_ess(control, 7, 4000) == (4000, 0)
    accepted = control.states[GRID].last_reported

    await control.clock.advance(7)
    control.report(0, source=BATTERY, notify=False)
    if bad_report == "invalid_class":
        report_wrong_grid_class(control, 4000)
    else:
        control.report(200, notify=False)
        control.states[GRID].last_reported = accepted - timedelta(seconds=1)
    await settle(control)
    if bad_report == "invalid_class":
        assert_status(control, "invalid")
        assert_peak_status(control, "monitoring_only", "grid_invalid")
    assert_command(control, 0, ACTION_IDLE, "none")


@pytest.mark.parametrize("target_control", [BATTERY_CONFIG], indirect=True)
async def test_invalid_zero_reports_pause_charge_without_earning_headroom(target_control):
    control = target_control
    control.report(6000)
    control.report(0, source=BATTERY, notify=False)
    await start(control, action=ACTION_CHARGE)
    for _ in range(9):
        await control.clock.advance(60)
        report_wrong_grid_class(control, 0)
        await settle(control)
        assert_status(control, "invalid")
        assert_peak_status(control, "monitoring_only", "grid_invalid")
        assert control.coord.data.peak_allowance_w is None
        assert_command(control, 0, ACTION_IDLE, "none")

    await sample_pair(control, 60, 6000, 0)
    assert_status(control, "ready")
    assert_peak_status(control, "available")
    assert_allowance(control, 4000)


@pytest.mark.parametrize("target_control", [{"entities": {CONF_GRID_CONSUMPTION_ENTITY: IMPORT}}], indirect=True)
@pytest.mark.parametrize(
    ("early_watts", "later_kwh", "allowance", "late_watts"),
    [(None, 100.5, 6000, 8000), (None, 1, 4000, 8000), (2000, 100 + 1 / 3, 8000, 10000)],
    ids=["verified-delta", "meter-reset", "live-and-cumulative-counted-once"],
)
async def test_midquarter_uses_only_verified_import(target_control, early_watts, later_kwh, allowance, late_watts):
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
    assert_peak_status(control, "monitoring_only", "battery_missing")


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


@pytest.mark.parametrize(
    "target_control",
    [{"entities": {**BATTERY_CONFIG["entities"], CONF_GRID_CONSUMPTION_ENTITY: IMPORT}}],
    indirect=True,
)
async def test_delayed_grid_sample_after_counter_does_not_resume_unbounded_charge(target_control):
    control = target_control
    control.report(None)
    report_import(control, 100)
    await start(control, action=ACTION_CHARGE)
    await control.clock.advance(180)
    report_import(control, 100.5)
    await settle(control)
    control.coord.hass.services.async_call.reset_mock()

    await control.clock.advance(1)
    control.report(7000, notify=False)
    control.states[GRID].last_reported = dt_util.utcnow() - timedelta(seconds=2)
    await settle(control)
    assert_status(control, "ready")
    assert_command(control, 0, ACTION_IDLE, "none")
    assert_peak_status(control, "monitoring_only", "grid_delayed")
    assert not any(value > 0 for value in writes(control.coord))

    await sample_pair(control, 7, 7000, 0)
    assert_peak_status(control, "available")
    assert_command(control, 4000, ACTION_DISCHARGE, "peak_discharge")
    assert ess_flow(control, 7000) == (4000, -3000)

    await control.clock.advance(1)
    report_import(control, 100.501)
    await settle(control)
    assert_peak_status(control, "available")
    assert await report_ess(control, 6, 7000) == (4000, -3000)


@pytest.mark.parametrize("target_control", [BATTERY_CONFIG], indirect=True)
@pytest.mark.parametrize("reject_neutral", [False, True], ids=["neutral-applied", "neutral-rejected"])
async def test_permanent_write_failure_publishes_actual_reserve_ram(target_control, reject_neutral):
    control = target_control
    await start_midquarter(control)
    assert control.switch.extra_state_attributes["reserve_intervention"] == "peak_discharge"
    active_command = ram(control)
    assert active_command != 0

    control.states[PERMANENT] = MockState("900")
    calls = control.coord.hass.services.async_call
    write = calls.side_effect
    calls.reset_mock()

    async def fail_permanent(domain, service, data, **kwargs):
        entity = data.get("entity_id")
        if entity == PERMANENT or (reject_neutral and entity == RAM and data["value"] == 0):
            raise HomeAssistantError("Setpoint write failed")
        await write(domain, service, data, **kwargs)

    calls.side_effect = fail_permanent
    await control.coord.async_refresh()
    assert writes(control.coord, PERMANENT) == [0]
    assert writes(control.coord) == [0]
    if reject_neutral:
        assert_command(control, active_command, intervention="peak_discharge")
    else:
        assert_command(control, 0, ACTION_IDLE, "none")


@pytest.mark.parametrize("target_control", [BATTERY_CONFIG], indirect=True)
async def test_failed_initial_reserve_write_publishes_ram_readback(target_control):
    control = target_control
    calls = control.coord.hass.services.async_call
    write = calls.side_effect

    async def fail_active(domain, service, data, **kwargs):
        if data.get("entity_id") == RAM and data["value"] != 0:
            raise HomeAssistantError("Reserve setpoint write failed")
        await write(domain, service, data, **kwargs)

    calls.side_effect = fail_active
    await start_midquarter(control)
    assert any(value != 0 for value in writes(control.coord))
    assert_command(control, 0, ACTION_IDLE, "none")


@pytest.mark.parametrize("target_control", [{**BATTERY_CONFIG, "soc": 32}], indirect=True)
async def test_failed_reserve_release_with_unknown_readback_retries(target_control):
    control = target_control
    await start_midquarter(control)
    assert_command(control, 4000, ACTION_DISCHARGE, "peak_discharge")
    calls = control.coord.hass.services.async_call
    write = calls.side_effect
    calls.reset_mock()

    async def fail_release(domain, service, data, **kwargs):
        if data.get("entity_id") == RAM:
            control.states[RAM] = MockState("unknown")
            raise HomeAssistantError("Reserve release was not acknowledged")
        await write(domain, service, data, **kwargs)

    calls.side_effect = fail_release
    control.report(None, source=BATTERY, notify=False)
    await settle(control)
    assert 0 in writes(control.coord)
    assert control.coord.data.target_setpoint is None
    assert control.switch.extra_state_attributes["reserve_intervention"] == "none"

    calls.side_effect = write
    await control.clock.advance(7)
    await settle(control)
    assert writes(control.coord)[-1] == 0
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
async def test_buffered_solar_report_from_before_outage_cannot_restore_refill(target_control):
    control = target_control
    control.report(-4500)
    control.report(4500, source=SOLAR)
    await start(control)
    assert_command(control, -1500, ACTION_PV_CHARGE, "solar_refill")

    await control.clock.advance(7)
    invalidated_at = dt_util.utcnow()
    control.report("unavailable", source=SOLAR, notify=False)
    await settle(control)
    assert_command(control, 0, ACTION_IDLE, "none")

    await control.clock.advance(1)
    control.report(4500, source=SOLAR, notify=False)
    control.states[SOLAR].last_reported = invalidated_at - timedelta(seconds=1)
    await settle(control)
    assert_command(control, 0, ACTION_IDLE, "none")

    await control.clock.advance(7)
    control.report(4500, source=SOLAR)
    await settle(control)
    assert_command(control, -1500, ACTION_PV_CHARGE, "solar_refill")


@pytest.mark.parametrize("target_control", [SOLAR_CONFIG], indirect=True)
async def test_equal_time_standalone_solar_increase_cannot_authorize_export(target_control):
    control = target_control
    control.coord.charge_power = 1000
    await control.clock.advance(7)
    control.report(20, source=SOC, notify=False)
    control.report(None, source=GRID, notify=False)
    control.report(500, source=SOLAR, notify=False)
    await start(control)
    assert_command(control, 0, ACTION_PV_CHARGE, "solar_refill")
    assert ess_flow(control, -500) == (0, 500)

    accepted = control.states[SOLAR].last_reported
    control.coord.hass.services.async_call.reset_mock()
    control.report(2500, source=SOLAR)
    assert control.states[SOLAR].last_reported == accepted
    await settle(control)
    commands = writes(control.coord)
    assert all(value >= 0 for value in commands), commands
    assert_command(control, 0)
    assert ess_flow(control, -500) == (0, 500)

    await control.clock.advance(7)
    control.report(2500, source=SOLAR)
    await settle(control)
    assert_status(control, "missing")
    assert_command(control, -1500, ACTION_PV_CHARGE, "solar_refill")
    assert ess_flow(control, -2500) == (-1500, 1000)


@pytest.mark.parametrize(
    "target_control",
    [{"soc": 32, "entities": {**BATTERY_CONFIG["entities"], CONF_SOLAR_SURPLUS_ENTITY: SOLAR}}],
    indirect=True,
)
@pytest.mark.parametrize("grid_ready", [True, False], ids=["grid-ready", "grid-missing"])
async def test_newer_battery_discharge_at_min_overrides_older_solar_surplus(target_control, grid_ready):
    control = target_control
    control.coord.charge_power = 1000
    control.report(2500, source=SOLAR)
    control.report(-2500)
    control.report(0, source=BATTERY, notify=False)
    await start(control)
    assert_command(control, -1500, ACTION_PV_CHARGE, "solar_refill")
    assert ess_flow(control, -2500) == (-1500, 1000)

    # The sun goes behind a cloud before the independent solar meter reports it.
    await control.clock.advance(7)
    control.report(20, source=SOC, notify=False)
    control.report(-1500, source=BATTERY, notify=False)
    control.report(-1500 if grid_ready else None, notify=False)
    await control.coord.async_refresh()
    assert_command(control, 0, ACTION_IDLE, "none")
    assert ess_flow(control, 0) == (0, 0)


@pytest.mark.parametrize(
    "target_control",
    [{"soc": 20, "entities": {**BATTERY_CONFIG["entities"], CONF_SOLAR_SURPLUS_ENTITY: SOLAR}}],
    indirect=True,
)
@pytest.mark.parametrize("lost", [GRID, BATTERY], ids=["grid-outage", "battery-outage"])
@pytest.mark.parametrize("demand", [0, 2000, -500], ids=["zero-surplus", "net-import", "reduced-surplus"])
async def test_meter_outage_does_not_restore_disproved_solar_at_min(target_control, lost, demand):
    control = target_control
    control.coord.charge_power = 1000
    control.report(2500, source=SOLAR, notify=False)
    await control.clock.advance(7)
    # New grid and battery samples show less surplus than the older solar report.
    control.report(demand, notify=False)
    control.report(0, source=BATTERY, notify=False)
    await switch_for(control, "discharge_allowed").async_turn_off()
    await start(control)
    expected_flow = max(0, demand), max(0, -demand)
    assert_command(control, expected_flow[0])
    assert ess_flow(control, demand) == expected_flow

    await control.clock.advance(7)
    control.coord.hass.services.async_call.reset_mock()
    control.report(None, source=lost)
    await settle(control)
    commands = writes(control.coord)
    assert all(value >= 0 for value in commands), commands
    assert_command(control, 0, ACTION_IDLE, "none")
    # With the paired reading lost, native Min SOC protection prevents discharge.
    assert ess_flow(control, demand, discharge_limit=0) == expected_flow

    await control.clock.advance(7)
    control.report(2500, source=SOLAR)
    await settle(control)
    assert control.states[lost] is None
    assert_command(control, -1500, ACTION_PV_CHARGE, "solar_refill")
    assert writes(control.coord)[-1] == -1500
    assert ess_flow(control, -2500) == (-1500, 1000)


@pytest.mark.parametrize(
    "target_control",
    [{"soc": 20, "entities": {**BATTERY_CONFIG["entities"], CONF_SOLAR_SURPLUS_ENTITY: SOLAR}}],
    indirect=True,
)
@pytest.mark.parametrize(
    ("source", "watts", "remaining_surplus"),
    [(BATTERY, -1500, 0), (SOLAR, 0, 0), (SOLAR, 500, 500), (SOLAR, "unavailable", 0)],
    ids=["battery-first", "solar-at-zero", "solar-below-charge-limit", "solar-unavailable"],
)
async def test_early_meter_update_cannot_export_battery_at_min(target_control, source, watts, remaining_surplus):
    control = target_control
    control.coord.charge_power = 1000
    control.report(2500, source=SOLAR, notify=False)
    control.report(0, source=BATTERY, notify=False)
    control.report(-2500, notify=False)
    await switch_for(control, "discharge_allowed").async_turn_off()
    await start(control)
    assert_command(control, -1500, ACTION_PV_CHARGE, "solar_refill")
    assert ess_flow(control, -2500) == (-1500, 1000)

    await control.clock.advance(3)
    control.coord.hass.services.async_call.reset_mock()
    control.report(watts, source=source)
    await settle(control)
    assert all(value >= 0 for value in writes(control.coord))
    assert_command(control, 0)
    assert ess_flow(control, -remaining_surplus) == (0, remaining_surplus)
    if not remaining_surplus:
        assert_command(control, 0, ACTION_IDLE, "none")

    await control.clock.advance(7)
    control.report(2500, source=SOLAR, notify=False)
    await sample_pair(control, 0, -2500, 0)
    assert_command(control, -1500, ACTION_PV_CHARGE, "solar_refill")


@pytest.mark.parametrize(
    "target_control",
    [{"soc": 32, "entities": {**BATTERY_CONFIG["entities"], CONF_SOLAR_SURPLUS_ENTITY: SOLAR}}],
    indirect=True,
)
@pytest.mark.parametrize(
    ("idle", "surplus", "soc", "refill_target"),
    [(0, 4500, 40, -1500), (-500, 500, 43, 0)],
    ids=["zero-idle-at-target", "negative-idle-above-hysteresis"],
)
async def test_ordinary_idle_resumes_at_target_with_paired_surplus(target_control, idle, surplus, soc, refill_target):
    control = target_control
    await control.numbers["idle_setpoint"].async_set_native_value(idle)
    control.report(surplus, source=SOLAR, notify=False)
    control.report(-surplus)
    control.report(0, source=BATTERY, notify=False)
    await start(control)
    assert_command(control, refill_target, ACTION_PV_CHARGE, "solar_refill")
    assert await report_ess(control, 7, -surplus) == (refill_target, surplus + refill_target)

    control.report(soc, source=SOC, notify=False)
    await settle(control)
    assert_command(control, idle, ACTION_IDLE, "none")
    control.coord.peak_import_limit = 0
    await settle(control)
    assert_command(control, idle, ACTION_IDLE, "none")


@pytest.mark.parametrize(
    "target_control",
    [{"soc": 90, "entities": {**BATTERY_CONFIG["entities"], CONF_SOLAR_SURPLUS_ENTITY: SOLAR}}],
    indirect=True,
)
async def test_idle_at_target_preserves_latched_max_soc_charge_protection(target_control):
    control = target_control
    control.report(4500, source=SOLAR, notify=False)
    control.report(-4500)
    control.report(0, source=BATTERY, notify=False)
    await start(control)
    await control.numbers["target_soc"].async_set_native_value(89)
    control.report(89, source=SOC, notify=False)
    await sample_pair(control, 7, -4500, 0)

    assert_command(control, -4500)
    assert ess_flow(control, -4500) == (-4500, 0)
    assert control.switch.extra_state_attributes["reserve_intervention"] != "solar_refill"


@pytest.mark.parametrize("target_control", [SOLAR_CONFIG], indirect=True)
async def test_refill_reports_when_setpoint_bounds_cannot_limit_charge_power(target_control):
    control = target_control
    control.coord.charge_power = 1000
    control.coord.min_grid_setpoint = -500
    control.report(4500, source=SOLAR)
    control.report(-4500)
    await start(control)
    assert_command(control, -500)
    assert ess_flow(control, -4500) == (-500, 4000)
    assert_peak_status(control, "limited", "setpoint_bounds")


@pytest.mark.parametrize("target_control", [SOLAR_CONFIG], indirect=True)
async def test_off_while_refill_write_is_pending_clears_ram_before_refresh_returns(target_control):
    control = target_control
    control.coord.charge_power = 1000
    control.report(0, source=SOLAR)
    await start(control)
    await control.clock.advance(1)
    calls = control.coord.hass.services.async_call
    write = calls.side_effect
    issued, released = asyncio.Event(), asyncio.Event()

    async def delay_refill(domain, service, data, **kwargs):
        if data.get("entity_id") == RAM and data["value"] < 0 and not issued.is_set():
            issued.set()
            await released.wait()
        await write(domain, service, data, **kwargs)

    calls.side_effect = delay_refill
    control.report(2500, source=SOLAR, notify=False)
    task = asyncio.create_task(control.coord.async_refresh())
    try:
        await asyncio.wait_for(issued.wait(), timeout=2)
        control.coord.control_mode = MODE_OFF
    finally:
        released.set()
        await task
    assert writes(control.coord)[-2:] == [-1500, 0]
    assert_command(control, 0, ACTION_IDLE, "none")


@pytest.mark.parametrize("target_control", [{**BATTERY_CONFIG, "soc": 32}], indirect=True)
async def test_infeasible_min_soc_target_uses_most_protective_grid_bound(target_control):
    control = target_control
    control.coord.max_grid_setpoint = 4500
    await start_midquarter(control)
    assert await report_ess(control, 7, 6000) == (4000, -2000)

    control.report(20, source=SOC, notify=False)
    await control.coord.async_refresh()
    assert_command(control, 4500)
    assert ess_flow(control, 6000) == (4500, -1500)
    assert_peak_status(control, "limited", "setpoint_bounds")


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


@pytest.mark.parametrize(
    "target_control",
    [{"soc": 32, "entities": {**BATTERY_CONFIG["entities"], CONF_SOLAR_SURPLUS_ENTITY: SOLAR}}],
    indirect=True,
)
@pytest.mark.parametrize("stop", ["off", "watchdog", "target-toggle"])
async def test_peak_has_priority_over_refill_and_each_stop_clears_active_ram(target_control, stop):
    control = target_control
    control.report(4500, source=SOLAR)
    control.report(6000)
    control.report(0, source=BATTERY, notify=False)
    await start(control)
    assert_command(control, 4000, ACTION_DISCHARGE, "peak_discharge")
    assert ess_flow(control, 6000) == (4000, -2000)

    await report_ess(control, 7, -4500)
    assert_command(control, -1500, ACTION_PV_CHARGE, "solar_refill")
    assert ess_flow(control, -4500) == (-1500, 3000)
    if stop == "off":
        await control.mode.async_select_option(MODE_OFF)
    elif stop == "watchdog":
        control.report("unavailable", source=SOC, notify=False)
    else:
        await control.switch.async_turn_off()
    await meter(control, 7, 6000)
    assert_command(control, 0, ACTION_IDLE, "none")
    assert writes(control.coord)[-1] == 0
