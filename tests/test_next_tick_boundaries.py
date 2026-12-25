"""Control edits across GX write, verification, and startup boundaries."""

from unittest.mock import patch

import pytest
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

from .conftest import MockState
from .test_grid_consumer import consumer  # noqa: F401
from .test_next_tick import mode_select, number
from .test_ram_setpoint import RAM, writes
from .test_tariffs import select_mode, start_hass  # noqa: F401


async def _reject_small_charge_edit(coord, states):
    power = number(coord, "charge_power")
    await power.async_set_native_value(2000)
    assert float(states[RAM].state) == 2000
    gx = coord.config_entry.runtime_data
    gx.writes.clear()
    gx.fail.add("ram")
    await power.async_set_native_value(2100)
    gx.fail.clear()
    assert coord.data.desired_action == ACTION_CHARGE
    assert coord.data.target_setpoint == 2100
    assert gx.control.commands.latest["ram"].state == "failed"
    assert writes(coord) == []
    assert float(states[RAM].state) == 2000


async def test_failed_edit_retries_once_despite_delayed_readback(consumer):
    coord, _, clock, _, states = consumer
    await _reject_small_charge_edit(coord, states)
    gx = coord.config_entry.runtime_data
    gx.defer.add("ram")
    await coord.async_request_refresh()
    assert writes(coord) == []
    await clock.advance(RAM_REFRESH_SECONDS)
    assert writes(coord) == [2100]
    assert float(states[RAM].state) == 2000
    await coord.async_request_refresh()
    assert writes(coord) == [2100]
    states[RAM] = MockState("2100")
    await clock.advance(1)
    assert gx.reads[-1] == "ram"
    assert gx.control.commands.latest["ram"].state == "confirmed"


async def test_idle_supersedes_failed_charge_edit(consumer):
    coord, _, clock, _, states = consumer
    await _reject_small_charge_edit(coord, states)
    await mode_select(coord).async_select_option(MODE_MANUAL)
    await clock.advance(RAM_REFRESH_SECONDS)
    assert coord.data.desired_action == ACTION_IDLE
    assert writes(coord) == [0, 0]


@pytest.mark.parametrize(
    ("soc", "expected_action", "target"), [("50", ACTION_DISCHARGE, -3000), ("5", ACTION_IDLE, 0)]
)
async def test_active_slot_replaced_during_charge_write(consumer, soc, expected_action, target):
    coord, _, clock, _, states = consumer
    now = dt_util.now().replace(hour=12, minute=15)
    with patch.object(dt_util, "now", return_value=now):
        await mode_select(coord).async_select_option(MODE_MANUAL)
        coord.set_hour_action(now.hour, ACTION_CHARGE)
        await clock.drain()
        assert coord.data.desired_action == ACTION_CHARGE
        gx = coord.config_entry.runtime_data
        gx.writes.clear()
        gx.defer.add("ram")
        await number(coord, "charge_power").async_set_native_value(4000)
        assert writes(coord) == [4000]

        gx.defer.clear()
        states["sensor.battery_soc"] = MockState(soc)
        coord.set_hour_action(now.hour, ACTION_DISCHARGE)
        await clock.drain()
        assert (coord.data.desired_action, coord.data.target_setpoint) == (expected_action, target)
        assert writes(coord) == [4000, target]
        await clock.advance(1)
        assert gx.control.commands.latest["ram"].state == "confirmed"


@pytest.mark.parametrize("grace_seconds", [90, 0], ids=["soc-recovers", "watchdog-stops"])
async def test_restored_mode_waits_for_first_usable_soc(start_hass, grace_seconds):
    mode = "select.victron_charge_control_control_mode"
    async with start_hass(100, 20, "5") as (hass, coord):
        entry = coord.config_entry
        hass.config_entries.async_update_entry(entry, options={
            **entry.options, CONF_SAFETY_STARTUP_GRACE_SECONDS: grace_seconds,
        })
        await select_mode(hass, MODE_FORCE_CHARGE)

    missing = {"sensor.battery_soc": ("unavailable", {})}
    async with start_hass(100, 20, "5", extra_states=missing) as (hass, coord):
        assert coord.data.desired_action == ACTION_IDLE
        assert start_hass.gx.writes == []
        assert hass.states.get(mode).state == (MODE_FORCE_CHARGE if grace_seconds else MODE_OFF)

        hass.states.async_set("sensor.battery_soc", "50")
        await hass.async_block_till_done()
        await coord.async_refresh()
        if grace_seconds:
            assert coord.data.desired_action == ACTION_CHARGE
            assert start_hass.gx.writes == [("ram", 3000)]
        else:
            assert hass.states.get(mode).state == MODE_OFF
            assert coord.data.desired_action == ACTION_IDLE
            assert start_hass.gx.writes == []
