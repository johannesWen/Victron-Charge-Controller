"""Coordinator regressions for control edits across write and startup boundaries."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from custom_components.victron_charge_control.const import (
    ACTION_CHARGE,
    ACTION_DISCHARGE,
    ACTION_IDLE,
    CONF_SAFETY_STARTUP_GRACE_SECONDS,
    MODE_FORCE_CHARGE,
    MODE_MANUAL,
    MODE_OFF,
    RAM_REFRESH_SECONDS,
)
from custom_components.victron_charge_control.coordinator import VictronChargeControlCoordinator
from custom_components.victron_charge_control.number import NUMBERS, VictronCCNumber
from custom_components.victron_charge_control.select import ControlModeSelect

from .conftest import MockState
from .test_grid_consumer import consumer  # noqa: F401
from .test_ram_setpoint import PERMANENT, RAM, writes


async def _reject_small_charge_edit(coord, states):
    desc = next(setting for setting in NUMBERS if setting.key == "charge_power")
    power = VictronCCNumber(coord, coord.config_entry, desc)
    power.async_write_ha_state = MagicMock()
    await power.async_set_native_value(2000)
    assert float(states[RAM].state) == 2000
    service = coord.hass.services.async_call
    successful = service.side_effect
    service.reset_mock()
    service.side_effect = HomeAssistantError("RAM write rejected")

    await power.async_set_native_value(2100)
    service.side_effect = successful
    assert coord.data.desired_action == ACTION_CHARGE
    assert coord.data.target_setpoint == 2100
    assert writes(coord) == [2100]
    assert float(states[RAM].state) == 2000


async def test_failed_edit_retries_once_despite_delayed_readback(consumer):
    coord, _, clock, _, states = consumer
    await _reject_small_charge_edit(coord, states)
    # A successful service return can precede the device's readback.
    coord.hass.services.async_call.side_effect = None
    await coord.async_request_refresh()
    assert writes(coord) == [2100, 2100]
    assert float(states[RAM].state) == 2000
    await coord.async_request_refresh()
    assert writes(coord) == [2100, 2100]
    await clock.advance(RAM_REFRESH_SECONDS)
    assert writes(coord) == [2100, 2100, 2100]


async def test_idle_supersedes_failed_charge_edit(consumer):
    coord, _, clock, _, states = consumer
    await _reject_small_charge_edit(coord, states)
    mode = ControlModeSelect(coord, coord.config_entry)
    mode.async_write_ha_state = MagicMock()
    await mode.async_select_option(MODE_MANUAL)  # Empty schedule.
    await clock.advance(RAM_REFRESH_SECONDS)
    assert coord.data.desired_action == ACTION_IDLE
    assert writes(coord) == [2100, coord.idle_setpoint]


@pytest.mark.parametrize(
    ("soc", "expected_action"), [("50", ACTION_DISCHARGE), ("5", ACTION_IDLE)]
)
async def test_active_slot_replaced_during_charge_write(consumer, soc, expected_action):
    coord, _, clock, _, states = consumer
    now = dt_util.now().replace(hour=12, minute=15)
    coord.control_mode = MODE_MANUAL
    with patch.object(dt_util, "now", return_value=now):
        coord.set_hour_action(now.hour, ACTION_CHARGE)
        await clock.drain()
        assert coord.data.desired_action == ACTION_CHARGE

        service = coord.hass.services.async_call
        successful = service.side_effect
        started = asyncio.Event()
        release = asyncio.Event()

        async def hold_charge_write(domain, name, data, **kwargs):
            if data.get("entity_id") == RAM and data["value"] == 4000:
                started.set()
                await release.wait()
            await successful(domain, name, data, **kwargs)

        service.side_effect = hold_charge_write
        service.reset_mock()
        coord.charge_power = 4000
        snapshots = []
        unsubscribe = coord.async_add_listener(lambda: snapshots.append(coord.data))
        updating = asyncio.create_task(coord.async_request_refresh())
        try:
            await asyncio.wait_for(started.wait(), timeout=2)
            coord.set_hour_action(now.hour, ACTION_DISCHARGE)
            states["sensor.battery_soc"] = MockState(soc)
            await asyncio.sleep(0)  # Let the edit's requested refresh run.
            assert writes(coord) == [4000]
        finally:
            release.set()
            await updating
            await clock.drain()
            unsubscribe()

    expected_target = (
        -coord.discharge_power if expected_action == ACTION_DISCHARGE else coord.idle_setpoint
    )
    assert (snapshots[0].desired_action, snapshots[0].target_setpoint) == (
        expected_action, expected_target
    )
    assert writes(coord) == [4000, expected_target]


@pytest.mark.parametrize("grace_seconds", [90, 0], ids=["soc-recovers", "watchdog-stops"])
async def test_restored_mode_waits_for_first_usable_soc(mock_hass, mock_config_entry, grace_seconds):
    mock_config_entry.options[CONF_SAFETY_STARTUP_GRACE_SECONDS] = grace_seconds
    states = {RAM: MockState("0"), PERMANENT: MockState("0")}
    mock_hass.states.get.side_effect = states.get
    coord = VictronChargeControlCoordinator(mock_hass, mock_config_entry)
    mode = ControlModeSelect(coord, mock_config_entry)
    mode.async_get_last_state = AsyncMock(return_value=MockState(MODE_FORCE_CHARGE))
    with patch.object(CoordinatorEntity, "async_added_to_hass", new=AsyncMock()):
        await mode.async_added_to_hass()
    assert mode.current_option == MODE_FORCE_CHARGE

    # Run startup's requested refresh with the SOC entity still missing.
    coord.async_request_refresh = coord.async_refresh
    with (
        patch("custom_components.victron_charge_control.coordinator.async_track_state_change_event"),
        patch("custom_components.victron_charge_control.coordinator.async_track_time_change"),
    ):
        try:
            await coord.async_setup()
            assert coord.data.desired_action == ACTION_IDLE
            assert all(value == coord.idle_setpoint for value in writes(coord))
            assert mode.current_option == (MODE_FORCE_CHARGE if grace_seconds else MODE_OFF)

            mock_hass.services.async_call.reset_mock()
            states["sensor.battery_soc"] = MockState("50")
            await coord.async_refresh()
            if grace_seconds:
                assert coord.data.desired_action == ACTION_CHARGE
                assert writes(coord) == [coord.charge_power]
            else:
                assert mode.current_option == MODE_OFF
                assert coord.data.desired_action == ACTION_IDLE
                assert all(value == coord.idle_setpoint for value in writes(coord))
        finally:
            await coord.async_shutdown()
