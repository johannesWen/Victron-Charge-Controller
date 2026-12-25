"""Next-tick control decisions through HA entity commands and coordinator updates."""

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest
from homeassistant.util import dt as dt_util

from custom_components.victron_charge_control.const import (
    ACTION_CHARGE, ACTION_DISCHARGE, ACTION_IDLE, CONF_EXPORT_PRICE_FORMULA, DOMAIN, MODE_AUTO,
    MODE_FORCE_CHARGE, MODE_FORCE_DISCHARGE, MODE_MANUAL, MODE_OFF,
)
from custom_components.victron_charge_control.number import NUMBERS, VictronCCNumber
from custom_components.victron_charge_control.select import ControlModeSelect
from custom_components.victron_charge_control.switch import SWITCHES, VictronCCSwitch

from .conftest import MockState, make_epex_data
from .test_gx_actions import status
from .test_grid_consumer import consumer, native_consumer, solar_consumer  # noqa: F401
from .test_ram_setpoint import PERMANENT, RAM, writes
from .test_tariffs import select_mode, start_hass  # noqa: F401


def mode_select(coord):
    mode = ControlModeSelect(coord, coord.config_entry)
    mode.async_write_ha_state = MagicMock()
    return mode


def number(coord, key):
    description = next(item for item in NUMBERS if item.key == key)
    entity = VictronCCNumber(coord, coord.config_entry, description)
    entity.async_write_ha_state = MagicMock()
    return entity


def permission_switch(coord, key):
    description = next(item for item in SWITCHES if item.key == key)
    switch = VictronCCSwitch(coord, coord.config_entry, description)
    switch.async_write_ha_state = MagicMock()
    return switch


@pytest.mark.parametrize(
    ("force_mode", "action", "watts"),
    [(MODE_FORCE_CHARGE, ACTION_CHARGE, 3000), (MODE_FORCE_DISCHARGE, ACTION_DISCHARGE, -3000)],
)
async def test_force_selection_with_permissions_off(consumer, force_mode, action, watts):
    coord, _, _, _, _ = consumer
    mode = mode_select(coord)
    charge = permission_switch(coord, "charge_allowed")
    discharge = permission_switch(coord, "discharge_allowed")
    await mode.async_select_option(MODE_MANUAL)
    await charge.async_turn_off()
    await discharge.async_turn_off()
    assert coord.data.desired_action == ACTION_IDLE
    coord.config_entry.runtime_data.writes.clear()

    await mode.async_select_option(force_mode)

    assert charge.available and discharge.available
    assert not charge.is_on and not discharge.is_on
    assert coord.data.desired_action == action
    assert writes(coord) == [watts]


@pytest.mark.parametrize("scheduled_mode", [MODE_AUTO, MODE_MANUAL])
@pytest.mark.parametrize(
    ("force_mode", "permission", "action"),
    [(MODE_FORCE_CHARGE, "charge_allowed", ACTION_CHARGE),
     (MODE_FORCE_DISCHARGE, "discharge_allowed", ACTION_DISCHARGE)],
)
async def test_permission_edit_during_force_governs_return_to_schedule(
    consumer, scheduled_mode, force_mode, permission, action,
):
    coord, _, clock, _, _ = consumer
    mode = mode_select(coord)
    switch = permission_switch(coord, permission)
    with patch.object(dt_util, "now", return_value=datetime(2026, 12, 5, 12, tzinfo=UTC)):
        await mode.async_select_option(scheduled_mode)
        coord.set_hour_action(12, action)
        await clock.drain()
        assert coord.data.desired_action == action

        await mode.async_select_option(force_mode)
        await switch.async_turn_off()
        assert not switch.is_on
        assert coord.data.desired_action == action

        await mode.async_select_option(scheduled_mode)
        assert not switch.is_on
        assert coord.data.desired_action == ACTION_IDLE

        await mode.async_select_option(force_mode)
        await switch.async_turn_on()
        assert switch.is_on
        await mode.async_select_option(scheduled_mode)
        assert switch.is_on
        assert coord.data.desired_action == action


@pytest.mark.parametrize("new_state", ["off", "on"])
@pytest.mark.parametrize(
    ("force_mode", "permission", "watts"),
    [(MODE_FORCE_CHARGE, "charge_allowed", 2000), (MODE_FORCE_DISCHARGE, "discharge_allowed", -2000)],
)
async def test_permission_published_while_force_ram_write_is_pending(
    start_hass, force_mode, permission, watts, new_state,
):
    async with start_hass(100, 20, "5") as (hass, coord):
        switch = f"switch.victron_charge_control_{permission}"
        await select_mode(hass, force_mode)
        if new_state == "on":
            await hass.services.async_call("switch", "turn_off", {"entity_id": switch}, blocking=True)
        assert hass.states.get(switch).state == ("on" if new_state == "off" else "off")
        gx = start_hass.gx
        gx.writes.clear()
        gx.defer.add("ram")
        coord.charge_power = coord.discharge_power = 2000
        await hass.services.async_call(
            "switch", f"turn_{new_state}", {"entity_id": switch}, blocking=True,
        )
        assert hass.states.get(switch).state == new_state
        assert gx.writes == [("ram", watts)]
        assert (await status(hass))["commands"]["ram"]["state"] == "sent"
        gx.defer.clear()
        hass.states.async_set(RAM, str(watts))
        await hass.async_block_till_done()
        assert (await status(hass))["commands"]["ram"]["state"] == "confirmed"


async def test_small_power_edit_writes_once_despite_lagged_readback(consumer):
    coord, _, _, _, _ = consumer
    power = number(coord, "charge_power")
    await power.async_set_native_value(2000)
    gx = coord.config_entry.runtime_data
    gx.writes.clear()
    gx.defer.add("ram")
    await power.async_set_native_value(2100)
    await coord.async_request_refresh()
    assert writes(coord) == [2100]


@pytest.mark.parametrize("echo_during_write", [False, True])
async def test_edit_during_write_corrects_a_matching_stale_readback(consumer, echo_during_write):
    coord, _, clock, _, states = consumer
    power = number(coord, "charge_power")
    await power.async_set_native_value(2000)
    gx = coord.config_entry.runtime_data
    gx.writes.clear()
    gx.defer.add("ram")

    await power.async_set_native_value(2100)
    # Without a new report the reader retains the original timestamp.
    del states[RAM]
    if echo_during_write:
        await clock.advance(0.1)
        states[RAM] = MockState("2000")
    gx.defer.clear()
    await power.async_set_native_value(2000)
    assert writes(coord) == [2100, 2000]
    assert coord.data.target_setpoint == 2000
    await clock.advance(1.5)
    assert gx.reads[-1] == "ram"
    assert gx.control.commands.latest["ram"].state == "confirmed"


async def test_min_soc_edit_releases_full_discharge_within_deadband(solar_consumer):
    coord, _, _, _, states = solar_consumer
    coord.control_mode = MODE_FORCE_DISCHARGE
    coord.min_soc = 20
    coord.discharge_power = 100
    states["sensor.battery_soc"] = MockState("25")
    await coord.async_request_refresh()
    states["sensor.battery_soc"] = MockState("20")
    await coord.async_request_refresh()
    assert coord.data.discharge_solar_only
    coord.config_entry.runtime_data.writes.clear()

    await number(coord, "min_soc").async_set_native_value(10)

    assert coord.data.desired_action == ACTION_DISCHARGE
    assert writes(coord) == [-100]


async def test_successive_edits_supersede_pending_writes(consumer):
    coord, _, clock, _, _ = consumer
    power = number(coord, "charge_power")
    gx = coord.config_entry.runtime_data
    gx.writes.clear()
    gx.defer.add("ram")
    await power.async_set_native_value(2100)
    await power.async_set_native_value(2200)
    gx.defer.clear()
    await power.async_set_native_value(2300)
    await clock.advance(1)

    assert coord.data.target_setpoint == 2300
    assert writes(coord) == [2100, 2200, 2300]
    assert gx.control.commands.latest["ram"].state == "confirmed"


async def test_reselect_auto_preserves_active_override_and_soc_confirmation(consumer):
    coord, _, clock, _, states = consumer
    start = datetime(2026, 12, 5, 12, tzinfo=UTC)
    mode = mode_select(coord)
    states["sensor.epex_spot"] = MockState("50", {"data": make_epex_data([(12, 50)], "2026-12-05")})
    coord.cheapest_hours = coord.expensive_hours = 0

    with patch.object(dt_util, "now", return_value=start) as now:
        await mode.async_select_option(MODE_AUTO)
        states["sensor.battery_soc"] = MockState("100")
        coord.set_hour_action(12, ACTION_CHARGE)
        await clock.drain()
        assert coord.data.desired_action == ACTION_IDLE
        states["sensor.battery_soc"] = MockState("50")
        await coord.async_request_refresh()
        now.return_value = start + timedelta(seconds=15)
        await mode.async_select_option(MODE_AUTO)
        coord.set_hour_action(12, ACTION_DISCHARGE, "2026-12-06")
        await clock.drain()
        assert coord.data.desired_action == ACTION_IDLE
        assert coord.data.discharge_hours[0]["date"] == "2026-12-06"

        now.return_value = start + timedelta(seconds=30)
        await coord.async_request_refresh()

    assert coord.data.desired_action == ACTION_CHARGE


async def test_grid_limit_edit_skips_matching_readback_then_applies_lower_limit(consumer):
    coord, _, _, _, _ = consumer
    await number(coord, "charge_power").async_set_native_value(2000)
    limit = number(coord, "max_grid_setpoint")
    coord.config_entry.runtime_data.writes.clear()
    await limit.async_set_native_value(2000)
    assert writes(coord) == []
    await limit.async_set_native_value(1950)
    assert coord.data.target_setpoint == 1950
    assert writes(coord) == [1950]

    await limit.async_set_native_value(1900)

    assert coord.data.target_setpoint == 1900
    assert writes(coord) == [1950, 1900]


async def test_replan_changes_current_action_and_future_slot_starts_on_time(consumer):
    coord, _, _, _, states = consumer
    start = datetime(2026, 12, 5, 12, tzinfo=UTC)
    mode = mode_select(coord)
    states["sensor.epex_spot"] = MockState("5", {"data": make_epex_data([(12, 5), (13, 8)], "2026-12-05")})
    coord.cheapest_hours, coord.expensive_hours, coord.charge_price_threshold = 1, 0, 10

    with patch.object(dt_util, "now", return_value=start) as now:
        await mode.async_select_option(MODE_AUTO)
        assert coord.data.desired_action == ACTION_CHARGE

        states["sensor.epex_spot"] = MockState("15", {"data": make_epex_data([(12, 15), (13, 8)], "2026-12-05")})
        assert coord.calculate_auto_schedule()
        await coord.async_request_refresh()
        assert coord.data.desired_action == ACTION_IDLE
        assert coord.data.charge_hours[0]["hour"] == 13
        now.return_value = start + timedelta(hours=1)
        await coord.async_request_refresh()
        assert coord.data.desired_action == ACTION_CHARGE
        now.return_value += timedelta(hours=1)
        await coord.async_request_refresh()
        assert coord.data.desired_action == ACTION_IDLE


async def test_mode_edits_before_next_refresh_use_latest_selection(native_consumer):
    coord, _, clock, _, _ = native_consumer
    mode = mode_select(coord)
    await mode.async_select_option(MODE_MANUAL)
    assert coord.data.desired_action == ACTION_IDLE
    coord.config_entry.runtime_data.writes.clear()
    await mode.async_select_option(MODE_FORCE_CHARGE)
    await mode.async_select_option(MODE_FORCE_DISCHARGE)
    await clock.advance(1)

    assert coord.data.desired_action == ACTION_DISCHARGE
    assert writes(coord) == [3000, -3000]


@pytest.mark.parametrize(
    ("restored_mode", "action", "watts"),
    [(MODE_MANUAL, ACTION_IDLE, 0), (MODE_FORCE_CHARGE, ACTION_CHARGE, 3000)],
)
async def test_platform_restore_refresh_waits_for_permission_and_stored_plan(
    start_hass, monkeypatch, restored_mode, action, watts,
):
    monkeypatch.setattr(dt_util, "now", lambda: datetime(2026, 12, 5, 12, 15, tzinfo=UTC))
    switch = "switch.victron_charge_control_charge_allowed"
    hour = dt_util.now().hour
    async with start_hass(100, 20, "5") as (hass, _):
        await select_mode(hass, restored_mode)
        await hass.services.async_call("switch", "turn_off", {"entity_id": switch}, blocking=True)
        await hass.services.async_call(
            DOMAIN, "set_hour_action", {"hour": hour, "action": ACTION_CHARGE}, blocking=True,
        )
        await hass.async_block_till_done()

    async with start_hass(100, 20, "5") as (hass, coord):
        assert coord.data.charge_hours[0]["hour"] == hour
        assert hass.states.get(switch).state == "off"
        assert coord.data.desired_action == action
        assert start_hass.gx.writes == [("ram", watts)]


async def test_small_active_target_recovers_after_permanent_fallback_failure(consumer):
    coord, _, clock, _, states = consumer
    states[PERMANENT] = MockState("123")
    gx = coord.config_entry.runtime_data
    gx.writes.clear()
    gx.fail.add("permanent")
    await number(coord, "charge_power").async_set_native_value(100)
    assert coord.data.desired_action == ACTION_CHARGE
    assert gx.control.commands.latest["permanent"].state == "failed"
    gx.fail.clear()
    await clock.advance(59.99)
    assert not gx.writes

    await clock.advance(1.51)
    assert gx.writes == [("permanent", 0), ("ram", 100)]


async def test_selecting_force_charge_during_scheduled_restart_confirms_demand(consumer):
    coord, _, clock, _, states = consumer
    mode = mode_select(coord)
    now = dt_util.now()
    await mode.async_select_option(MODE_MANUAL)
    states["sensor.battery_soc"] = MockState("100")
    coord.set_hour_action(now.hour, ACTION_CHARGE)
    await clock.drain()
    states["sensor.battery_soc"] = MockState("50")
    await coord.async_request_refresh()
    assert coord.data.desired_action == ACTION_IDLE
    coord.config_entry.runtime_data.writes.clear()

    await mode.async_select_option(MODE_FORCE_CHARGE)

    assert coord.data.desired_action == ACTION_CHARGE
    assert writes(coord) == [coord.charge_power]


@pytest.mark.parametrize(
    ("mode", "unsafe_soc", "expected_mode"),
    [(MODE_FORCE_CHARGE, "100", MODE_FORCE_CHARGE),
     (MODE_FORCE_DISCHARGE, "0", MODE_FORCE_DISCHARGE),
     (MODE_FORCE_CHARGE, "unavailable", MODE_OFF),
     (MODE_FORCE_DISCHARGE, "unavailable", MODE_OFF)],
)
async def test_second_ram_write_cannot_exhaust_safety_rechecks(
    native_consumer, mode, unsafe_soc, expected_mode,
):
    coord, _, clock, _, states = native_consumer
    gx = coord.config_entry.runtime_data
    coord.charge_allowed = coord.discharge_allowed = False
    coord.charge_power = coord.discharge_power = 2000
    gx.writes.clear()
    await mode_select(coord).async_select_option(mode)
    states["sensor.battery_soc"] = MockState("51")
    gx.defer.add("ram")
    await clock.advance(5)
    gx.defer.clear()

    states["sensor.battery_soc"] = MockState(unsafe_soc)
    await coord.async_refresh()
    await clock.drain()
    target = 2000 if mode == MODE_FORCE_CHARGE else -2000
    assert writes(coord) == [target, target, 0]
    assert coord.control_mode == expected_mode
    assert coord.data.desired_action == ACTION_IDLE


@pytest.mark.parametrize("old_readback", ["0", "100"])
@pytest.mark.parametrize("failure", [None, "first", "correction"])
async def test_reverted_permanent_fallback_precedes_active_ram(
    consumer, old_readback, failure,
):
    coord, _, clock, _, states = consumer
    states[PERMANENT] = MockState(old_readback)
    gx = coord.config_entry.runtime_data
    gx.writes.clear()
    idle = number(coord, "idle_setpoint")
    if failure == "first":
        gx.fail.add("permanent")
    else:
        gx.defer.add("permanent")
    await idle.async_set_native_value(500)
    await number(coord, "charge_power").async_set_native_value(3100)
    await idle.async_set_native_value(0)
    assert gx.writes == ([] if failure == "first" else [("permanent", 500)])

    gx.defer.clear()
    gx.fail.clear()
    if old_readback == "0" and failure != "correction":
        # A stale match cannot supersede a failed or outstanding permanent write.
        await clock.advance(0.5 if failure == "first" else 2.5)
        assert "permanent" in gx.reads
        assert writes(coord) == [3100]
        return

    if failure == "correction":
        states[PERMANENT] = MockState("500")
        gx.fail.add("permanent")
    await clock.advance(60)
    assert not writes(coord)
    if failure == "correction":
        gx.fail.clear()
        await clock.advance(60)
        assert not writes(coord)
    await clock.advance(1)
    assert gx.writes[-2:] == [("permanent", 0), ("ram", 3100)]


async def test_idle_setting_edit_skips_confirmed_ram_target(consumer):
    coord, _, clock, _, _ = consumer
    await number(coord, "charge_power").async_set_native_value(100)
    await clock.advance(0.5)
    gx = coord.config_entry.runtime_data
    gx.writes.clear()
    await number(coord, "idle_setpoint").async_set_native_value(100)
    await mode_select(coord).async_select_option(MODE_MANUAL)
    await clock.advance(0.5)
    assert coord.data.target_setpoint == 100
    assert gx.writes == [("permanent", 100)]


@pytest.mark.parametrize("source", ["tariff", "market", "market_and_equivalent_tariff"])
async def test_reduced_export_limit_always_preempts_deadband(consumer, source):
    coord, _, _, _, states = consumer
    coord.control_mode = MODE_FORCE_DISCHARGE
    coord.discharge_power = 2000
    coord.grid_feed_in_control_enabled = True
    coord.grid_feed_in_price_threshold = 1
    coord.reduced_max_grid_feed_in = 1900
    await coord.async_request_refresh()
    assert coord.data.target_setpoint == -2000
    coord.config_entry.runtime_data.writes.clear()

    if source != "tariff":
        states["sensor.epex_spot"] = MockState("0", {"unit_of_measurement": "ct/kWh"})
    if source == "market":
        await coord.async_request_refresh()
    else:
        await coord.async_set_tariff(CONF_EXPORT_PRICE_FORMULA, "0" if source == "tariff" else "price + 0")

    assert coord.data.target_setpoint == -1900
    assert writes(coord) == [-1900]


async def test_same_ram_state_reported_again_after_write_can_confirm_new_target(consumer):
    coord, _, clock, _, states = consumer
    power = number(coord, "charge_power")
    await power.async_set_native_value(2000)
    gx = coord.config_entry.runtime_data
    gx.writes.clear()
    gx.defer.add("ram")
    await power.async_set_native_value(2100)
    await power.async_set_native_value(2000)
    await clock.advance(0.5)
    assert gx.reads == ["ram"]
    assert gx.control.commands.latest["ram"].state == "sent"
    states[RAM] = MockState("2000")
    await clock.advance(0.5)
    assert gx.control.commands.latest["ram"].state == "confirmed"
    assert writes(coord) == [2100, 2000]


@pytest.mark.parametrize("report_timing", ["cached", "during_timeout", "after_timeout"])
async def test_grid_limit_supersedes_ram_command_with_uncertain_outcome(consumer, report_timing):
    coord, _, clock, _, states = consumer
    power = number(coord, "charge_power")
    await power.async_set_native_value(2000)
    gx = coord.config_entry.runtime_data
    gx.writes.clear()
    gx.defer.add("ram")
    await power.async_set_native_value(5000)
    del states[RAM]
    if report_timing == "during_timeout":
        await clock.advance(0.5)
        states[RAM] = MockState("2000")
    await clock.advance(2)
    assert gx.control.commands.latest["ram"].state == (
        "mismatch" if report_timing == "during_timeout" else "timeout"
    )
    if report_timing == "after_timeout":
        states[RAM] = MockState("2000")

    gx.defer.clear()
    await number(coord, "max_grid_setpoint").async_set_native_value(2000)
    assert coord.data.target_setpoint == 2000
    assert writes(coord) == [5000, 2000]
    await clock.advance(1)
    assert gx.control.commands.latest["ram"].state == "confirmed"


async def test_idle_edit_retries_after_failure_but_stops_on_fresh_divergence(consumer):
    coord, _, clock, _, states = consumer
    await mode_select(coord).async_select_option(MODE_MANUAL)
    gx = coord.config_entry.runtime_data
    gx.writes.clear()
    gx.fail.add("ram")
    await number(coord, "idle_setpoint").async_set_native_value(100)
    await clock.advance(0.5)
    assert gx.control.commands.latest["ram"].state == "failed"
    gx.fail.clear()
    await clock.advance(6)
    assert gx.writes == [("permanent", 100), ("ram", 100)]
    assert gx.control.commands.latest["ram"].state == "confirmed"

    states[RAM] = MockState("125")
    await clock.advance(1)
    assert coord.control_mode == MODE_OFF
    assert gx.control.conflict
    assert writes(coord) == [100]


@pytest.mark.parametrize(
    "trigger", ["idle_edit", "echo_during_timeout", "stop_after_edit", "active_to_idle", "off", "soc_cutoff"],
)
async def test_idle_verification_and_cleanup_after_lagged_echo(consumer, trigger):
    coord, _, clock, _, states = consumer
    mode = mode_select(coord)
    idle = number(coord, "idle_setpoint")
    editing_idle = trigger in ("idle_edit", "echo_during_timeout", "stop_after_edit")
    if editing_idle:
        await mode.async_select_option(MODE_MANUAL)
    else:
        await idle.async_set_native_value(150)
    await clock.advance(0.5)

    gx = coord.config_entry.runtime_data
    gx.writes.clear()
    gx.defer.add("ram")
    del states[RAM]
    if editing_idle:
        await idle.async_set_native_value(150)
        await clock.advance(0.5)
    elif trigger == "soc_cutoff":
        states["sensor.battery_soc"] = MockState("100")
        await coord.async_request_refresh()
    else:
        await mode.async_select_option(MODE_OFF if trigger == "off" else MODE_MANUAL)
    assert writes(coord) == [150]

    if trigger == "echo_during_timeout":
        states[RAM] = MockState("150")
    await clock.advance(2)
    assert gx.control.commands.latest["ram"].state == (
        "confirmed" if trigger == "echo_during_timeout" else "timeout"
    )
    states[RAM] = MockState("150")
    gx.defer.clear()
    if trigger == "stop_after_edit":
        await mode.async_select_option(MODE_OFF)
    await clock.advance(5)
    assert coord.data.desired_action == ACTION_IDLE
    assert writes(coord) == [150, 150]
    assert float(states[PERMANENT].state) == 150
    if trigger in ("off", "stop_after_edit"):
        assert not gx.control.cleanup
        states[RAM] = MockState("unknown")
        await clock.advance(5)
        assert writes(coord) == [150, 150]


@pytest.mark.parametrize(("setting", "value", "watts"), [
    ("max_soc", 40, 0), ("max_grid_setpoint", 1000, 1000),
])
async def test_protective_edit_preempts_pending_charge_during_refresh_cooldown(
    native_consumer, setting, value, watts,
):
    coord, _, clock, _, _ = native_consumer
    mode = mode_select(coord)
    await mode.async_select_option(MODE_MANUAL)
    gx = coord.config_entry.runtime_data
    gx.writes.clear()
    started, release = gx.saving = asyncio.Event(), asyncio.Event()
    charging = asyncio.create_task(mode.async_select_option(MODE_FORCE_CHARGE))
    try:
        await asyncio.wait_for(started.wait(), 1)
        await number(coord, setting).async_set_native_value(value)
    finally:
        release.set()
    await charging
    await clock.advance(1)
    assert 3000 not in writes(coord)
    assert coord.data.target_setpoint == watts
