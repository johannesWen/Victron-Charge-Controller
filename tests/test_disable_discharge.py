"""Charge-window policy and ownership of the GX RAM discharge override."""

import asyncio
from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from custom_components.victron_charge_control.const import (
    MODE_AUTO, MODE_FORCE_CHARGE, MODE_FORCE_DISCHARGE, MODE_MANUAL, MODE_OFF,
)
from custom_components.victron_charge_control.coordinator import VictronChargeControlCoordinator
from custom_components.victron_charge_control.switch import SWITCHES, VictronCCSwitch

from .conftest import MockConfigEntry, MockState
from .test_price_intervals import price
from .test_grid_consumer import consumer  # noqa: F401


def writes(gx, target="hold"):
    return [value for role, value in gx.writes if role == target]


@pytest.fixture
def hold(consumer):
    coord, _, clock, _, states = consumer
    gx = coord.config_entry.runtime_data
    desc = next(desc for desc in SWITCHES if desc.key == "disable_discharge")
    switch = VictronCCSwitch(coord, coord.config_entry, desc)
    switch.async_write_ha_state = MagicMock()
    return coord, switch, gx, clock, states


@pytest.mark.parametrize("mode", [MODE_FORCE_CHARGE, MODE_AUTO, MODE_MANUAL])
@pytest.mark.parametrize("constraint", ["none", "max_soc", "zero_power", "charge_not_allowed"])
async def test_hold_tracks_window_even_when_charging_pauses(hold, mode, constraint):
    coord, switch, gx, clock, states = hold
    await coord.async_set_mode(mode)
    if mode != MODE_FORCE_CHARGE:
        coord.set_hour_action(dt_util.now().hour, "charge")
        await clock.drain()
    if constraint == "max_soc":
        states["sensor.battery_soc"] = MockState("100")
    elif constraint == "zero_power":
        coord.charge_power = 0
    elif constraint == "charge_not_allowed":
        coord.charge_allowed = False
    await switch.async_turn_on()
    assert writes(gx) == [0]
    await clock.advance(15)
    assert writes(gx) == [0, 0, 0, 0]
    await coord.async_set_mode(MODE_OFF)
    await clock.advance(5)
    assert writes(gx) == [0, 0, 0, 0, -1]
    assert not gx.control.cleanup


@pytest.mark.parametrize("mode", [MODE_AUTO, MODE_MANUAL])
@pytest.mark.parametrize("kind", ["pv_overlap", "pv_only", "yesterday", "tomorrow", "other_hour"])
async def test_only_current_regular_slots_hold(hold, mode, kind):
    coord, switch, gx, clock, _ = hold
    await coord.async_set_mode(mode)
    now = dt_util.now()
    if kind.startswith("pv"):
        coord.set_hour_action(now.hour, "pv_charge")
        if kind == "pv_overlap":
            coord.set_charge_hours(coord.pv_charge_hours)
    else:
        offset = {"yesterday": -24, "tomorrow": 24, "other_hour": 1}[kind]
        start = now + timedelta(hours=offset)
        coord.set_charge_hours([(start, start + timedelta(hours=1))])
    await clock.drain()
    await switch.async_turn_on()
    assert writes(gx) == []
    coord.set_hour_action(now.hour, "charge")
    await clock.drain()
    assert writes(gx) == [0]
    coord.set_hour_action(now.hour, "pv_charge")
    await clock.drain()
    assert writes(gx) == [0, -1]


@pytest.mark.parametrize("stop", ["toggle", "off", "discharge", "window", "watchdog"])
async def test_release_bypasses_action_debounce(hold, stop):
    coord, switch, gx, clock, states = hold
    await switch.async_turn_on()
    coord.action_confirm_seconds = 600
    if stop == "toggle":
        await switch.async_turn_off()
    elif stop == "watchdog":
        states["sensor.battery_soc"] = MockState("unavailable")
        await coord.async_request_refresh()
    else:
        await coord.async_set_mode({"off": MODE_OFF, "discharge": MODE_FORCE_DISCHARGE, "window": MODE_MANUAL}[stop])
    assert writes(gx) == [0, -1]
    await clock.advance(5)
    assert writes(gx) == [0, -1]


@pytest.mark.parametrize("pv_next", [False, True])
async def test_quarter_boundary_releases_hold(hold, monkeypatch, pv_next):
    coord, switch, gx, clock, states = hold
    await coord.async_set_mode(MODE_MANUAL)
    start = dt_util.now().replace(minute=0, second=0, microsecond=0)
    current = start + timedelta(minutes=14, seconds=59)
    monkeypatch.setattr(dt_util, "now", lambda: current)
    boundary = start + timedelta(minutes=15)
    states["sensor.epex_spot"] = MockState("5", {"data": [price(start), price(boundary)]})
    await coord.async_request_refresh()
    coord.set_slot_action(start.isoformat(), "charge")
    if pv_next:
        coord.set_slot_action(boundary.isoformat(), "pv_charge")
    await clock.drain()
    await switch.async_turn_on()
    assert writes(gx) == [0]
    current = boundary
    await coord.async_request_refresh()
    assert writes(gx) == [0, -1]
    await clock.advance(5)
    assert writes(gx) == [0, -1]


async def test_independent_refresh_deadlines_ignore_event_storms(hold):
    coord, switch, gx, clock, _ = hold
    await clock.advance(2)
    gx.writes.clear()
    await switch.async_turn_on()
    for _ in range(10):
        await coord.async_request_refresh()
    assert gx.writes == [("hold", 0)]
    await clock.advance(3)
    assert gx.writes == [("hold", 0), ("ram", 3000)]
    await clock.advance(2)
    assert gx.writes == [("hold", 0), ("ram", 3000), ("hold", 0)]
    await clock.advance(3)
    assert gx.writes[-1] == ("ram", 3000)
    assert len(gx.writes) == 4


@pytest.mark.parametrize("role", ["hold", "ram"])
async def test_failed_release_retains_cleanup_and_retries_in_off(hold, role):
    coord, switch, gx, clock, _ = hold
    await switch.async_turn_on()
    await clock.advance(1)
    gx.fail.add(role)
    await coord.async_set_mode(MODE_OFF)
    await clock.advance(1)
    assert role in gx.control.cleanup
    assert gx.saved
    gx.fail.clear()
    await clock.advance(5)
    assert writes(gx) == [0, -1]
    assert writes(gx, "ram") == [3000, 0]
    assert not gx.control.cleanup
    assert not gx.saved


@pytest.mark.parametrize("initial", [None, -1, 0, 250, "bad"])
async def test_external_hold_is_never_claimed_or_released(hold, initial):
    coord, switch, gx, clock, _ = hold
    gx.sample(hold=initial)
    await switch.async_turn_on()
    await clock.advance(5)
    await coord.async_set_mode(MODE_OFF)
    await clock.advance(1)
    assert writes(gx) == ([0, 0, -1] if initial in (None, -1) else [])
    assert writes(gx, "ram") == [3000, 3000, 0]
    assert not gx.control.cleanup


async def test_failed_hold_warns_and_retries_without_stopping_import(hold):
    coord, switch, gx, clock, _ = hold
    gx.fail.add("hold")
    await switch.async_turn_on()
    await clock.advance(5)
    assert coord.control_mode == MODE_FORCE_CHARGE
    assert "hold" in gx.control.warnings
    assert writes(gx) == []
    assert writes(gx, "ram") == [3000, 3000]
    gx.fail.clear()
    await clock.advance(6)
    assert writes(gx) == [0]
    assert "hold" not in gx.control.warnings
    await switch.async_turn_off()
    assert writes(gx) == [0, -1]


@pytest.mark.parametrize("during", ["off", "takeover", "unavailable"])
async def test_hold_persistence_rechecks_ownership_before_writing(hold, during):
    coord, switch, gx, clock, states = hold
    started, release = gx.saving = asyncio.Event(), asyncio.Event()
    enabling = asyncio.create_task(switch.async_turn_on())
    try:
        await asyncio.wait_for(started.wait(), 1)
        if during == "off":
            stopping = asyncio.create_task(coord.async_set_mode(MODE_OFF), eager_start=True)
        else:
            states[gx.sources["hold"]] = MockState("250" if during == "takeover" else "bad")
        assert writes(gx) == []
    finally:
        release.set()
    await enabling
    if during == "off":
        await stopping
    else:
        await switch.async_turn_off()
    await clock.advance(5)
    assert writes(gx) == []
    assert "hold" not in gx.control.cleanup


async def test_switch_restore_and_unavailable_override(hold):
    coord, switch, gx, _, _ = hold
    assert not switch.is_on and switch.available
    gx.generation = None
    switch.async_get_last_state = AsyncMock(return_value=MockState("on"))
    with patch.object(CoordinatorEntity, "async_added_to_hass", AsyncMock()):
        await switch.async_added_to_hass()
    assert switch.is_on and not writes(gx)
    gx.generation = "ready"
    await coord.async_request_refresh()
    assert switch.is_on and writes(gx) == [0]
    gx.generation = None
    assert switch.available
    await switch.async_turn_off()
    assert not switch.available
    with pytest.raises(ServiceValidationError):
        await switch.async_turn_on()
    assert writes(gx) == [0]


@pytest.mark.parametrize("load_failure", [True, False])
async def test_old_release_marker_cannot_transfer_to_gx(mock_hass, mock_store, load_failure):
    marker = "number.old_discharge_power"
    mock_store._data = {"discharge_release_entity": marker}
    original = mock_store.async_load
    if load_failure:
        mock_store.async_load = AsyncMock(side_effect=OSError("cannot read"))
    entry = MockConfigEntry(data={
        "installation_id": "aabbccddeeff",
        "binding": {"settings": "0", "hub4": "0"},
        "epex_spot_entity": "sensor.epex_spot",
    })
    coord = VictronChargeControlCoordinator(mock_hass, entry)
    coord.async_request_refresh = coord.async_refresh
    coord.disable_discharge = True
    await coord.async_setup()
    try:
        if load_failure:
            with pytest.raises(ServiceValidationError):
                await coord.async_set_mode(MODE_FORCE_CHARGE)
            mock_store.async_load = original
            mock_hass.loop.time.return_value = 5
            await coord.async_refresh()
        with pytest.raises(ServiceValidationError):
            await coord.async_set_mode(MODE_FORCE_CHARGE)
        assert coord.control_mode == MODE_OFF
    finally:
        await coord.async_shutdown()
    assert mock_store._data["discharge_release_entity"] == marker
    mock_hass.services.async_call.assert_not_awaited()
    assert entry.runtime_data.writes == []
