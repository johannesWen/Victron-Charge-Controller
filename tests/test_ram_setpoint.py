"""Dual-actuator lifecycle regressions using the native GX guard."""


from types import MappingProxyType

import pytest
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util

from custom_components.victron_charge_control.const import (
    ACTION_IDLE, CONF_AC_GRID_SETPOINT_ENTITY, DOMAIN, MODE_FORCE_CHARGE, MODE_FORCE_DISCHARGE,
    MODE_MANUAL, MODE_OFF,
)
from .conftest import MOCK_CONFIG_DATA, MockState
from .test_gx_actions import MODE, set_mode
from .test_gx_flow import controller_hass as controller_hass
from .test_grid_consumer import consumer  # noqa: F401


RAM = "number.ac_grid_setpoint"
PERMANENT = "number.grid_setpoint"


def writes(coord, entity=RAM):
    gx = coord.config_entry.runtime_data
    return [value for role, value in gx.writes if gx.sources[role] == entity]


@pytest.mark.parametrize("ram", [None, "", "sensor.wrong", PERMANENT])
async def test_old_or_invalid_entry_restores_off_without_actuating(controller_hass, mock_store, ram):
    hass = controller_hass
    data = dict(MOCK_CONFIG_DATA)
    data.pop(CONF_AC_GRID_SETPOINT_ENTITY)
    if ram is not None:
        data[CONF_AC_GRID_SETPOINT_ENTITY] = ram
    entry = ConfigEntry(
        domain=DOMAIN, title="Saved controller", data=data, options={},
        version=1, minor_version=2, source="user", unique_id=DOMAIN,
        discovery_keys=MappingProxyType({}), subentries_data=None,
    )
    mock_store._data = {"charge_hours": [["2099-10-30", 12]]}
    calls = []
    hass.bus.async_listen(EVENT_CALL_SERVICE, lambda event: calls.append(event.data["domain"]))
    await hass.config_entries.async_add(entry)
    assert entry.state is ConfigEntryState.LOADED
    assert entry.data.get("migration_pending")
    assert entry.data.get(CONF_AC_GRID_SETPOINT_ENTITY) == ram
    assert hass.states.is_state(MODE, MODE_OFF)
    assert hass.states.is_state("sensor.victron_charge_control_charge_hours", "2099-10-30:12")
    with pytest.raises(ServiceValidationError):
        await set_mode(hass, MODE_FORCE_CHARGE)
    assert not mock_store.save_calls
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert "number" not in calls


@pytest.mark.parametrize("failure", ["lag", "publish"])
async def test_active_target_waits_for_confirmed_permanent_idle(consumer, failure):
    coord, _, clock, _, states = consumer
    gx = coord.config_entry.runtime_data
    gx.writes.clear()
    states[PERMANENT] = MockState("900")
    (gx.defer if failure == "lag" else gx.fail).add("permanent")
    coord.charge_power = 4000
    await coord.async_request_refresh()
    await clock.advance(5)
    assert writes(coord, PERMANENT) == ([0] if failure == "lag" else [])
    assert not writes(coord)

    # A late readback needs confirmation by a fresh read before reactivation.
    states[PERMANENT] = MockState("0")
    await clock.advance(1)
    assert writes(coord) == [4000]
    assert not coord.hass.services.async_call.called


@pytest.mark.parametrize("operation", ["disable", "invalid"])
async def test_consumer_clear_during_fallback_recomputes_ram(consumer, operation):
    coord, switch, clock, change, states = consumer
    gx = coord.config_entry.runtime_data
    change("50")
    await switch.async_turn_on()
    await clock.advance(5)
    assert writes(coord)[-1] == 3050
    coord.setpoint_deadband = 200
    gx.writes.clear()
    gx.defer.add("permanent")
    states[PERMANENT] = MockState("900")
    await coord.async_request_refresh()
    assert gx.writes == [("permanent", 0)]
    if operation == "disable":
        await switch.async_turn_off()
    else:
        change("unavailable")
        await clock.drain()
    states[PERMANENT] = MockState("0")
    await clock.advance(0.5)
    assert writes(coord) == [3000]
    assert coord.data.target_setpoint == 3000
    assert coord.data.setpoint_calculation["grid_consumer_w"] == 0


@pytest.mark.parametrize("discharge_power", [100, 3000])
async def test_soc_reduction_preempts_ram_verification(consumer, discharge_power):
    coord, _, clock, change, states = consumer
    gx = coord.config_entry.runtime_data
    coord.min_soc = 20
    coord.discharge_power = discharge_power
    coord.setpoint_deadband = 200
    change("1500", source="sensor.solar")
    coord.update_entity_references({**coord.config_entry.data, "solar_surplus_entity": "sensor.solar"})
    states["sensor.battery_soc"] = MockState("25")
    await clock.drain()
    gx.writes.clear()
    gx.defer.add("ram")
    await coord.async_set_mode(MODE_FORCE_DISCHARGE)
    states["sensor.battery_soc"] = MockState("20")
    await coord.async_request_refresh()
    assert writes(coord) == [-1500 - discharge_power, -1500]
    assert coord.data.discharge_solar_only
    assert coord.data.target_setpoint == -1500


@pytest.mark.parametrize("delta", [50, 150, 201])
async def test_event_deadband_expires_on_refresh(consumer, delta):
    coord, _, clock, change, _ = consumer
    coord.setpoint_deadband = 200
    await coord.async_set_mode(MODE_FORCE_DISCHARGE)
    gx = coord.config_entry.runtime_data
    gx.writes.clear()
    await clock.advance(2)
    change(str(delta), source="sensor.solar")
    coord.update_entity_references({**coord.config_entry.data, "solar_surplus_entity": "sensor.solar"})
    await clock.drain()
    assert coord.data.target_setpoint == -3000 - delta
    assert writes(coord) == ([] if delta < 200 else [-3201])
    await clock.advance(5)
    assert writes(coord)[-1] == -3000 - delta
    assert not writes(coord, PERMANENT)


@pytest.mark.parametrize("mode, target", [(MODE_FORCE_CHARGE, 3000), (MODE_FORCE_DISCHARGE, -3000)])
async def test_refresh_failure_retries_without_early_writes(consumer, mode, target):
    coord, _, clock, _, _ = consumer
    gx = coord.config_entry.runtime_data
    await coord.async_set_mode(mode)
    gx.writes.clear()
    gx.fail.add("ram")
    await clock.advance(5)
    assert gx.control.commands.latest["ram"].state == "failed"
    gx.fail.clear()
    await clock.advance(4.99)
    assert writes(coord) == []
    await clock.advance(0.01)
    assert writes(coord) == [target]


@pytest.mark.parametrize("role", ["ram", "feed_in"])
async def test_off_during_verification_corrects_ram_only(consumer, role):
    coord, _, clock, _, states = consumer
    gx = coord.config_entry.runtime_data
    await clock.advance(1)
    gx.defer.add(role)
    coord.grid_feed_in_control_enabled = True
    coord.default_max_grid_feed_in = 10000
    coord.charge_power = 4000
    await coord.async_request_refresh()
    assert ("feed_in", 10000) in gx.writes and ("ram", 4000) in gx.writes
    gx.writes.clear()
    await coord.async_set_mode(MODE_OFF)
    if role == "ram":
        assert gx.writes == []  # Cleanup waits for evidence of ownership.
        states[RAM] = MockState("4000")
        await clock.advance(0.5)
    assert gx.writes == [("ram", 0)]


@pytest.mark.parametrize("stop", ["off", "idle", "max_soc"])
async def test_stops_apply_idle_despite_deadband(consumer, stop):
    coord, _, clock, _, states = consumer
    coord.charge_power = 100
    coord.setpoint_deadband = 200
    await coord.async_request_refresh()
    await clock.advance(1)
    assert writes(coord)[-1] == 100
    if stop == "max_soc":
        states["sensor.battery_soc"] = MockState("100")
        await coord.async_request_refresh()
    else:
        await coord.async_set_mode(MODE_OFF if stop == "off" else MODE_MANUAL)
    assert writes(coord)[-1] == 0
    assert coord.data.desired_action == ACTION_IDLE
    await clock.advance(10)
    assert all(value == 0 for value in writes(coord)[2:])
    assert not writes(coord, PERMANENT)


async def test_failed_idle_reset_retries_then_stops(consumer):
    coord, _, clock, _, _ = consumer
    gx = coord.config_entry.runtime_data
    await clock.advance(1)
    gx.fail.add("ram")
    await coord.async_set_mode(MODE_OFF)
    assert "ram" in gx.control.cleanup
    gx.fail.clear()
    await clock.advance(5)
    assert writes(coord) == [3000, 0]
    await clock.advance(10)
    assert not gx.control.cleanup
    assert writes(coord) == [3000, 0]


async def test_disconnect_blocks_idle_until_reconnect_and_then_requires_release(consumer):
    coord, _, clock, _, _ = consumer
    gx = coord.config_entry.runtime_data
    await clock.advance(1)
    gx.generation = None
    await clock.advance(5)
    assert writes(coord) == [3000]
    assert coord.control_mode == MODE_OFF
    assert "ram" in gx.control.cleanup
    gx.generation = "reconnected"
    await clock.advance(5)
    assert writes(coord) == [3000, 0]
    assert not gx.control.cleanup
    with pytest.raises(ServiceValidationError):
        await coord.async_set_mode(MODE_FORCE_CHARGE)
    assert gx.control.release()
    await gx.control.flush()
    assert coord.control_mode == MODE_OFF
    await coord.async_set_mode(MODE_FORCE_CHARGE)
    assert writes(coord) == [3000, 0, 3000]


async def test_idle_with_consumer_adjustment_is_active(consumer):
    coord, switch, clock, _, _ = consumer
    await coord.async_set_mode(MODE_MANUAL)
    await switch.async_turn_on()
    await clock.advance(10)
    assert coord.data.desired_action == ACTION_IDLE
    assert writes(coord)[-2:] == [750, 750]
    assert not writes(coord, PERMANENT)


@pytest.mark.parametrize("action, expected", [("charge", 3000), ("discharge", -3000), ("pv_charge", -1000)])
async def test_scheduled_targets_route_only_to_ram(consumer, action, expected):
    coord, _, clock, change, _ = consumer
    await coord.async_set_mode(MODE_MANUAL)
    if action == "pv_charge":
        change("2000", source="sensor.solar")
        coord.update_entity_references({**coord.config_entry.data, "solar_surplus_entity": "sensor.solar"})
        coord.pv_charge_share = 50
    coord.set_hour_action(dt_util.now().hour, action)
    await clock.drain()
    await clock.advance(5)
    assert writes(coord)[-1] == expected
    assert not writes(coord, PERMANENT)
