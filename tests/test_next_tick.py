"""Next-tick control decisions through HA entity commands and coordinator updates."""

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from custom_components import victron_charge_control as integration
from custom_components.victron_charge_control.const import (
    ACTION_CHARGE, ACTION_DISCHARGE, ACTION_IDLE, CONF_EXPORT_PRICE_FORMULA, DOMAIN, MODE_AUTO,
    MODE_FORCE_CHARGE, MODE_FORCE_DISCHARGE, MODE_MANUAL, MODE_OFF,
)
from custom_components.victron_charge_control.number import NUMBERS, VictronCCNumber
from custom_components.victron_charge_control.select import ControlModeSelect
from custom_components.victron_charge_control.switch import SWITCHES, VictronCCSwitch

from .conftest import MockState, make_epex_data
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
    coord.hass.services.async_call.reset_mock()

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
        # Settle the initial setpoint and its state-change events so the switch's
        # next refresh runs immediately and waits for the simulated RAM device.
        await coord.async_refresh()
        await hass.async_block_till_done()
        await coord.async_refresh()
        assert hass.states.get(switch).state == ("on" if new_state == "off" else "off")

        started, release = asyncio.Event(), asyncio.Event()

        async def hold_ram_write(call):
            entity_id, value = call.data["entity_id"], call.data["value"]
            if entity_id == RAM and value == watts:
                started.set()
                await release.wait()
            hass.states.async_set(entity_id, str(value))

        hass.services.async_register("number", "set_value", hold_ram_write)
        coord.charge_power = coord.discharge_power = 2000
        edit = asyncio.create_task(hass.services.async_call(
            "switch", f"turn_{new_state}", {"entity_id": switch}, blocking=True,
        ))
        try:
            await asyncio.wait_for(started.wait(), 2)
            assert not edit.done()
            assert hass.states.get(switch).state == new_state
        finally:
            release.set()
            await edit
        assert float(hass.states.get(RAM).state) == watts


async def test_small_power_edit_writes_once_despite_lagged_readback(consumer):
    coord, _, _, _, _ = consumer
    power = number(coord, "charge_power")
    await power.async_set_native_value(2000)
    service = coord.hass.services.async_call
    service.reset_mock()
    service.side_effect = None  # The device still reports 2000.

    await power.async_set_native_value(2100)
    await coord.async_request_refresh()

    assert writes(coord) == [2100]


@pytest.mark.parametrize("echo_during_write", [False, True])
async def test_edit_during_write_corrects_a_matching_stale_readback(consumer, echo_during_write):
    coord, _, _, _, states = consumer
    power = number(coord, "charge_power")
    await power.async_set_native_value(2000)
    service = coord.hass.services.async_call
    service.reset_mock()
    started, release = asyncio.Event(), asyncio.Event()

    async def lagged_write(domain, name, data, **kwargs):
        if data.get("value") == 2100:
            started.set()
            await release.wait()

    if echo_during_write:
        states[RAM] = MockState("1950")
    service.side_effect = lagged_write
    updating = asyncio.create_task(power.async_set_native_value(2100))
    try:
        await asyncio.wait_for(started.wait(), 2)
        if echo_during_write:
            states[RAM] = MockState("2000")
        coord.charge_power = 2000
    finally:
        release.set()
        await updating

    assert writes(coord) == [2100, 2000]
    assert coord.data.target_setpoint == 2000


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
    coord.hass.services.async_call.reset_mock()

    await number(coord, "min_soc").async_set_native_value(10)

    assert coord.data.desired_action == ACTION_DISCHARGE
    assert writes(coord) == [-100]


async def test_edits_during_successive_writes_settle_before_publication(native_consumer):
    coord, _, _, _, _ = native_consumer
    power = number(coord, "charge_power")
    service = coord.hass.services.async_call
    device_write = service.side_effect
    service.reset_mock()

    async def edit_during_write(domain, name, data, **kwargs):
        if data.get("value") in (2100, 2200):
            coord.charge_power = data["value"] + 100
        await device_write(domain, name, data, **kwargs)

    service.side_effect = edit_during_write
    await power.async_set_native_value(2100)

    assert coord.data.target_setpoint == 2300
    assert writes(coord) == [2100, 2200, 2300]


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
    coord, _, _, _, states = consumer
    await number(coord, "charge_power").async_set_native_value(2000)
    limit = number(coord, "max_grid_setpoint")
    coord.hass.services.async_call.reset_mock()
    states[RAM] = MockState("1950")
    await limit.async_set_native_value(1950)
    assert coord.data.target_setpoint == 1950
    assert writes(coord) == []

    await limit.async_set_native_value(1900)

    assert coord.data.target_setpoint == 1900
    assert writes(coord) == [1900]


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
    coord.hass.services.async_call.reset_mock()
    await mode.async_select_option(MODE_FORCE_CHARGE)
    await mode.async_select_option(MODE_FORCE_DISCHARGE)
    await clock.advance(1)

    assert coord.data.desired_action == ACTION_DISCHARGE
    assert writes(coord) == [-coord.discharge_power]


@pytest.mark.parametrize(
    ("restored_mode", "action", "watts"),
    [(MODE_MANUAL, ACTION_IDLE, 0), (MODE_FORCE_CHARGE, ACTION_CHARGE, 3000)],
)
async def test_platform_restore_refresh_waits_for_permission_and_stored_plan(
    mock_hass, mock_config_entry, mock_store, restored_mode, action, watts,
):
    start = datetime(2026, 12, 5, 12, tzinfo=UTC)
    states = {
        RAM: MockState("0"), PERMANENT: MockState("0"),
        "sensor.battery_soc": MockState("50"),
    }
    mock_hass.states.get.side_effect = states.get
    mock_store._data = {"charge_hours": [["2026-12-05", 12]]}

    async def restore_platforms(entry, platforms):
        coord = mock_hass.data[DOMAIN][entry.entry_id]
        coord.async_request_refresh = coord.async_refresh
        mode = ControlModeSelect(coord, entry)
        mode.async_get_last_state = AsyncMock(return_value=MockState(restored_mode))
        await mode.async_added_to_hass()
        # A text entity can request a refresh while other platforms still restore.
        await coord.async_request_refresh()
        assert writes(coord) == []
        desc = next(setting for setting in SWITCHES if setting.key == "charge_allowed")
        permission = VictronCCSwitch(coord, entry, desc)
        permission.async_get_last_state = AsyncMock(return_value=MockState("off"))
        await permission.async_added_to_hass()

    mock_hass.config_entries.async_forward_entry_setups.side_effect = restore_platforms
    with (
        patch.object(dt_util, "now", return_value=start),
        patch.object(CoordinatorEntity, "async_added_to_hass", new=AsyncMock()),
        patch("custom_components.victron_charge_control.coordinator.async_track_state_change_event"),
        patch("custom_components.victron_charge_control.coordinator.async_track_time_change"),
        patch.object(integration, "async_register_commands"),
        patch.object(integration, "async_setup_services", new=AsyncMock()),
        patch.object(integration, "_async_register_card", new=AsyncMock()),
    ):
        await integration.async_setup_entry(mock_hass, mock_config_entry)
        coord = mock_hass.data[DOMAIN][mock_config_entry.entry_id]
        try:
            assert coord.data.charge_hours[0]["hour"] == 12
            assert not coord.charge_allowed
            assert coord.data.desired_action == action
            assert writes(coord) == [watts]
        finally:
            await coord.async_shutdown()


async def test_small_active_target_recovers_after_permanent_fallback_failure(consumer):
    coord, _, _, _, states = consumer
    states[PERMANENT] = MockState("123")
    service = coord.hass.services.async_call
    device_write = service.side_effect

    async def reject_fallback(domain, name, data, **kwargs):
        if data.get("entity_id") == PERMANENT:
            raise HomeAssistantError("permanent fallback rejected")
        await device_write(domain, name, data, **kwargs)

    service.side_effect = reject_fallback
    await number(coord, "charge_power").async_set_native_value(100)
    assert coord.data.desired_action == ACTION_CHARGE
    assert float(states[RAM].state) == 0
    service.side_effect = device_write
    service.reset_mock()

    await coord.async_request_refresh()

    assert writes(coord, PERMANENT) == [0]
    assert writes(coord) == [100]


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
    coord.hass.services.async_call.reset_mock()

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
    coord, _, _, _, states = native_consumer
    coord.control_mode = mode
    coord.charge_allowed = coord.discharge_allowed = False
    coord.charge_power = coord.discharge_power = 2000
    service = coord.hass.services.async_call
    service.reset_mock()
    readings = iter(["51", unsafe_soc])

    async def lagging_device(domain, name, data, **kwargs):
        if data.get("entity_id") == RAM and data["value"] != 0:
            states["sensor.battery_soc"] = MockState(next(readings))

    service.side_effect = lagging_device
    await coord.async_refresh()

    target = 2000 if mode == MODE_FORCE_CHARGE else -2000
    assert writes(coord) == [target, target, 0]
    assert coord.control_mode == expected_mode
    assert coord.data.desired_action == ACTION_IDLE


@pytest.mark.parametrize("old_readback", ["0", "100"])
@pytest.mark.parametrize("failure", [None, "first", "correction"])
async def test_reverted_permanent_fallback_precedes_active_ram(
    consumer, old_readback, failure,
):
    coord, _, _, _, states = consumer
    states[PERMANENT] = MockState(old_readback)
    device_write = coord.hass.services.async_call.side_effect
    calls = []

    async def lagging_device(domain, name, data, **kwargs):
        entity, target = data["entity_id"], data["value"]
        calls.append((entity, target))
        if (entity, target) == (PERMANENT, 500):
            coord.idle_setpoint = 0
            if old_readback != "0":
                states[PERMANENT] = MockState("0")  # An older echo during the write.
            if failure == "first":
                raise HomeAssistantError("timed out waiting for the first command")
        elif (entity, target) == (PERMANENT, 0) and failure == "correction":
            raise HomeAssistantError("permanent correction rejected")
        else:
            await device_write(domain, name, data, **kwargs)

    coord.hass.services.async_call.side_effect = lagging_device
    coord.idle_setpoint = 500
    coord.charge_power = 3100
    await coord.async_request_refresh()
    assert calls == [(PERMANENT, 500), (PERMANENT, 0), (RAM, 0 if failure == "correction" else 3100)]
    if failure == "correction":
        calls.clear()
        failure = None
        await coord.async_request_refresh()
        assert calls == [(PERMANENT, 0), (RAM, 3100)]


async def test_idle_setting_edit_skips_confirmed_ram_target(consumer):
    coord, _, _, _, states = consumer
    await mode_select(coord).async_select_option(MODE_MANUAL)
    states[RAM] = MockState("100")
    coord.hass.services.async_call.reset_mock()

    await number(coord, "idle_setpoint").async_set_native_value(100)
    await coord.async_request_refresh()

    assert coord.data.target_setpoint == 100
    assert writes(coord, PERMANENT) == [100]
    assert writes(coord) == []


@pytest.mark.parametrize("source", ["tariff", "market", "market_and_equivalent_tariff"])
async def test_reduced_limit_bypasses_deadband_only_for_effective_tariff_edit(consumer, source):
    coord, _, _, _, states = consumer
    coord.control_mode = MODE_FORCE_DISCHARGE
    coord.discharge_power = 2000
    coord.grid_feed_in_control_enabled = True
    coord.grid_feed_in_price_threshold = 1
    coord.reduced_max_grid_feed_in = 1900
    await coord.async_request_refresh()
    assert coord.data.target_setpoint == -2000
    coord.hass.services.async_call.reset_mock()

    if source != "tariff":
        states["sensor.epex_spot"] = MockState("0", {"unit_of_measurement": "ct/kWh"})
    if source == "market":
        await coord.async_request_refresh()
    else:
        await coord.async_set_tariff(CONF_EXPORT_PRICE_FORMULA, "0" if source == "tariff" else "price + 0")

    assert coord.data.target_setpoint == -1900
    assert writes(coord) == ([-1900] if source == "tariff" else [])


async def test_same_ram_state_reported_again_after_write_can_confirm_new_target(consumer):
    coord, _, _, _, states = consumer
    power = number(coord, "charge_power")
    await power.async_set_native_value(2000)
    coord.hass.services.async_call.side_effect = None
    readback = states[RAM]
    readback.last_reported = dt_util.utcnow()
    await power.async_set_native_value(2100)
    # HA mutates the timestamp on the existing State when a value is reported again.
    readback.last_reported += timedelta(seconds=1)
    coord.hass.services.async_call.reset_mock()

    await power.async_set_native_value(2000)

    assert coord.data.target_setpoint == 2000
    assert writes(coord) == []


@pytest.mark.parametrize(
    ("report_timing", "error"),
    [("cached", TimeoutError), ("during_timeout", HomeAssistantError), ("after_timeout", TimeoutError)],
)
async def test_grid_limit_supersedes_ram_command_with_uncertain_outcome(consumer, report_timing, error):
    coord, _, _, _, states = consumer
    power = number(coord, "charge_power")
    limit = number(coord, "max_grid_setpoint")
    await power.async_set_native_value(2000)
    service = coord.hass.services.async_call
    service.reset_mock()
    device_watts = 2000

    async def device_write(domain, name, data, **kwargs):
        nonlocal device_watts
        assert data["entity_id"] == RAM
        device_watts = data["value"]
        if device_watts == 5000:
            if report_timing == "during_timeout":
                states[RAM] = MockState("2000")  # An earlier command's delayed echo.
            raise error("response timed out")

    service.side_effect = device_write
    await power.async_set_native_value(5000)
    assert device_watts == 5000
    assert coord.data.desired_action == ACTION_CHARGE
    if report_timing == "after_timeout":
        device_watts = 2000  # Device was independently returned to the new limit.
        states[RAM] = MockState("2000")

    await limit.async_set_native_value(2000)

    assert coord.data.target_setpoint == device_watts == 2000
    assert writes(coord) == ([5000] if report_timing == "after_timeout" else [5000, 2000])


async def test_settled_idle_edit_retries_only_after_failure_or_fresh_divergence(consumer):
    coord, _, _, _, states = consumer
    await mode_select(coord).async_select_option(MODE_MANUAL)
    service = coord.hass.services.async_call
    service.reset_mock()
    device_write = service.side_effect
    fail_once = True

    async def lagged_ram(domain, name, data, **kwargs):
        nonlocal fail_once
        if data["entity_id"] != RAM:
            await device_write(domain, name, data, **kwargs)
        elif fail_once:
            fail_once = False
            raise HomeAssistantError("RAM write rejected")
        # Otherwise the RAM write succeeded while the reported value remains zero.

    service.side_effect = lagged_ram
    await number(coord, "idle_setpoint").async_set_native_value(100)
    await coord.async_request_refresh()  # Retry the rejected idle edit.
    await coord.async_request_refresh()  # The successful retry still has the old echo.

    assert writes(coord) == [100, 100]
    states[RAM] = MockState("0")  # A newer device report diverges from idle.
    await coord.async_request_refresh()
    await coord.async_request_refresh()
    assert coord.data.target_setpoint == 100
    assert writes(coord) == [100, 100, 100]


@pytest.mark.parametrize(
    "trigger", ["idle_edit", "echo_during_timeout", "stop_after_edit", "active_to_idle", "off", "soc_cutoff"],
)
async def test_fresh_idle_report_after_timeout_settles_only_routine_edits(consumer, trigger):
    coord, _, clock, _, states = consumer
    mode = mode_select(coord)
    idle = number(coord, "idle_setpoint")
    editing_idle = trigger in ("idle_edit", "echo_during_timeout", "stop_after_edit")
    if editing_idle:
        await mode.async_select_option(MODE_MANUAL)
    else:
        await idle.async_set_native_value(150)
    service = coord.hass.services.async_call
    device_write = service.side_effect
    service.reset_mock()

    async def timeout_on_ram(domain, name, data, **kwargs):
        if data.get("entity_id") == RAM:
            if trigger == "echo_during_timeout":
                states[RAM] = MockState("150")
            raise TimeoutError("RAM response timed out")
        await device_write(domain, name, data, **kwargs)

    service.side_effect = timeout_on_ram
    if editing_idle:
        await idle.async_set_native_value(150)
    elif trigger == "soc_cutoff":
        states["sensor.battery_soc"] = MockState("100")
        await coord.async_request_refresh()
    else:
        await mode.async_select_option(MODE_OFF if trigger == "off" else MODE_MANUAL)
    assert writes(coord) == [150]

    if trigger != "echo_during_timeout":
        states[RAM] = MockState("150")
    service.side_effect = device_write
    if trigger == "stop_after_edit":
        await mode.async_select_option(MODE_OFF)
    elif trigger != "echo_during_timeout":
        await coord.async_request_refresh()
    await clock.advance(5)  # A stale report still requires a scheduled retry.

    assert coord.data.desired_action == ACTION_IDLE
    expected_writes = [150] if trigger == "idle_edit" else [150, 150]
    assert writes(coord) == expected_writes
    assert float(states[PERMANENT].state) == 150
    states[RAM] = MockState("unknown")  # The inactive RAM target expired.
    await coord.async_request_refresh()
    assert writes(coord) == expected_writes

    await idle.async_set_native_value(175)
    assert writes(coord) == [*expected_writes, 175]
    states[RAM] = MockState("125")
    await coord.async_request_refresh()
    assert writes(coord) == [*expected_writes, 175, 175]
