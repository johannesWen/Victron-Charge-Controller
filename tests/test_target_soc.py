"""Target SOC reserve and whole-site grid power loss at the control boundary."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.core import Event, State
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from custom_components.victron_charge_control.const import (
    ACTION_CHARGE,
    ACTION_DISCHARGE,
    ACTION_IDLE,
    ACTION_PV_CHARGE,
    CONF_BATTERY_POWER_ENTITY,
    CONF_SOLAR_SURPLUS_ENTITY,
    MODE_FORCE_CHARGE,
    MODE_FORCE_DISCHARGE,
    MODE_MANUAL,
    MODE_OFF,
)
from custom_components.victron_charge_control.coordinator import VictronChargeControlCoordinator
from custom_components.victron_charge_control.number import NUMBERS, VictronCCNumber
from custom_components.victron_charge_control.select import ControlModeSelect
from custom_components.victron_charge_control.switch import SWITCHES, VictronCCSwitch

from .conftest import MOCK_CONFIG_DATA, MockConfigEntry, MockState
from .test_grid_consumer import Clock
from .test_ram_setpoint import PERMANENT, writes

BASE = datetime(2026, 11, 3, 12, tzinfo=UTC)
GRID = "sensor.whole_site_grid_power"
SOLAR = "sensor.solar_surplus"
BATTERY = "sensor.battery_power"
SOC = "sensor.battery_soc"
RAM = "number.ac_grid_setpoint"


@pytest.fixture
async def target_control(mock_hass, request, monkeypatch):
    config = getattr(request, "param", {})
    states = {
        SOC: MockState(str(config.get("soc", 60))),
        RAM: MockState("0"),
        "number.grid_setpoint": MockState("0"),
        "sensor.epex_spot": MockState("5", {"unit_of_measurement": "ct/kWh"}),
        "number.max_grid_feed_in": MockState("15000"),
    }
    entry = MockConfigEntry(data={**MOCK_CONFIG_DATA, **config.get("entities", {})})
    entry.options.update(config.get("options", {}))
    if config.get("grid", True):
        entry.data["grid_power_entity"] = GRID
    mock_hass.states.get.side_effect = states.get
    clock = Clock(mock_hass)
    listeners = {}

    def now(time_zone=None):
        return (BASE + timedelta(seconds=clock.now)).astimezone(time_zone or UTC)

    def subscribe(hass, entities, callback):
        listeners[callback] = (entities,) if isinstance(entities, str) else tuple(entities)
        return lambda: listeners.pop(callback, None)

    def report(value, unit="W", *, source=GRID, notify=True, stamp=None):
        stamp = stamp or now()
        attributes = {"unit_of_measurement": unit, "device_class": "power"}
        if source == SOC:
            attributes = {"unit_of_measurement": "%", "device_class": "battery"}
        new_state = None if value is None else State(
            source, str(value), attributes,
            last_changed=stamp, last_updated=stamp, last_reported=stamp,
        )
        old_state = states.get(source)
        states[source] = new_state
        if notify:
            event = Event("state_changed", {
                "entity_id": source, "old_state": old_state, "new_state": new_state,
            })
            for callback, entities in tuple(listeners.items()):
                if source in entities:
                    callback(event)

    async def write(domain, service, data, **kwargs):
        if (domain, service) == ("number", "set_value"):
            states[data["entity_id"]] = MockState(str(data["value"]))

    def create_task(coro, name=None, *, eager_start=True):
        task = asyncio.create_task(coro, name=name, eager_start=eager_start)
        mock_hass._scheduled_tasks.append(task)
        return task

    def run_job(job, *args, **kwargs):
        result = job.target(*args)
        return create_task(result) if asyncio.iscoroutine(result) else result

    report(500, notify=False)
    # Fixture seed predates the first acquisition issued by the test.
    report(2000, source=SOLAR, notify=False, stamp=BASE - timedelta(seconds=1))
    mock_hass.services.async_call.side_effect = write
    mock_hass.async_create_task.side_effect = create_task
    mock_hass.async_run_hass_job.side_effect = run_job
    mock_hass.loop.call_later.side_effect = (
        lambda delay, callback, *args: clock.call_at(clock.now + delay, callback, *args)
    )
    monkeypatch.setattr(dt_util, "now", now)
    monkeypatch.setattr(dt_util, "utcnow", now)
    monkeypatch.setattr(dt_util, "DEFAULT_TIME_ZONE", UTC)
    coord = VictronChargeControlCoordinator(mock_hass, entry)
    coord.action_confirm_seconds = 0

    mode = ControlModeSelect(coord, entry)
    numbers = {
        desc.key: VictronCCNumber(coord, entry, desc) for desc in NUMBERS
        if desc.key in {
            "min_soc", "target_soc", "max_soc", "pv_charge_share", "idle_setpoint", "setpoint_deadband",
        }
    }
    switch = VictronCCSwitch(coord, entry, next(desc for desc in SWITCHES if desc.key == "target_soc_mode"))
    for entity in (switch, mode, *numbers.values()):
        entity.async_write_ha_state = MagicMock()
    restored = {**numbers, "target_soc_mode": switch, "control_mode": mode}

    with (
        patch("custom_components.victron_charge_control.coordinator.async_track_state_change_event", side_effect=subscribe),
        patch("custom_components.victron_charge_control.coordinator.async_track_time_change"),
    ):
        with patch.object(CoordinatorEntity, "async_added_to_hass", new_callable=AsyncMock):
            for key, value in config.get("restore", {}).items():
                entity = restored[key]
                entity.async_get_last_state = AsyncMock(
                    return_value=MockState(value) if isinstance(value, str) else value
                )
                await entity.async_added_to_hass()
        await coord.async_setup()
        try:
            yield SimpleNamespace(
                coord=coord, clock=clock, states=states, report=report, switch=switch,
                mode=mode, numbers=numbers, entry=entry,
            )
        finally:
            await coord.async_shutdown()
            await clock.drain()
            for task in mock_hass._scheduled_tasks:
                if not task.cancelled():
                    assert task.exception() is None


async def settle(control):
    await control.clock.drain()
    # Action changes normally require two decisions even with zero confirmation time.
    await control.coord.async_refresh()
    await control.coord.async_refresh()


def assert_control(control, action, watts):
    assert control.coord.data.desired_action == action
    assert control.coord.data.target_setpoint == watts
    assert float(control.states[RAM].state) == watts


def assert_status(control, status, source=GRID):
    assert control.switch.extra_state_attributes["status"] == status
    assert control.switch.extra_state_attributes["source_entity"] == source


@pytest.mark.parametrize("target_control", [{"grid": False, "soc": 50}], indirect=True)
async def test_existing_entry_keeps_legacy_control_without_a_grid_meter(target_control):
    control = target_control
    assert control.numbers["target_soc"].native_value == 50
    assert not control.switch.is_on
    assert_status(control, "disabled", None)
    with pytest.raises(ServiceValidationError):
        await control.switch.async_turn_on()
    assert not control.switch.is_on

    await control.mode.async_select_option(MODE_FORCE_DISCHARGE)
    await settle(control)
    assert_control(control, ACTION_DISCHARGE, -3000)
    await control.mode.async_select_option(MODE_FORCE_CHARGE)
    await settle(control)
    assert_control(control, ACTION_CHARGE, 3000)
    control.report(control.numbers["max_soc"].native_value, source=SOC, notify=False)
    await control.clock.advance(5)
    assert_control(control, ACTION_IDLE, 0)


async def test_enabling_requires_strict_soc_order_and_keeps_state_on_rejection(target_control):
    control = target_control
    numbers = control.numbers
    for key in ("min_soc", "max_soc"):
        original = numbers[key].native_value
        await numbers[key].async_set_native_value(50)
        with pytest.raises(ServiceValidationError):
            await control.switch.async_turn_on()
        assert not control.switch.is_on
        await numbers[key].async_set_native_value(original)

    await control.switch.async_turn_on()
    await numbers["min_soc"].async_set_native_value(20)
    await numbers["target_soc"].async_set_native_value(55)
    await numbers["max_soc"].async_set_native_value(90)
    for key, value in (("min_soc", 55), ("target_soc", 20), ("target_soc", 90), ("max_soc", 55)):
        original = numbers[key].native_value
        with pytest.raises(ServiceValidationError):
            await numbers[key].async_set_native_value(value)
        assert numbers[key].native_value == original
    assert control.switch.is_on
    assert_status(control, "ready")


@pytest.mark.parametrize(("power", "unit"), [(625, "W"), (-625, "W"), (0.625, "kW"), (-0.625, "kW"), (0, "W")])
async def test_signed_grid_power_is_usable(target_control, power, unit):
    control = target_control
    control.report(power, unit)
    await control.switch.async_turn_on()
    await control.mode.async_select_option(MODE_FORCE_CHARGE)
    await settle(control)
    assert_status(control, "ready")
    assert_control(control, ACTION_CHARGE, 3000)


@pytest.mark.parametrize("mode", [MODE_MANUAL, MODE_FORCE_DISCHARGE])
@pytest.mark.parametrize("target_control", [{}, {"entities": {CONF_SOLAR_SURPLUS_ENTITY: SOLAR}}], indirect=True)
async def test_discharge_stops_on_the_first_decision_at_reserve(target_control, mode):
    control = target_control
    await control.switch.async_turn_on()
    await control.mode.async_select_option(mode)
    if mode == MODE_MANUAL:
        control.coord.set_hour_action(BASE.hour, ACTION_DISCHARGE, BASE.date().isoformat())
    await settle(control)
    expected = -5000 if CONF_SOLAR_SURPLUS_ENTITY in control.entry.data else -3000
    assert_control(control, ACTION_DISCHARGE, expected)

    control.coord.action_confirm_seconds = 30
    control.report(50, source=SOC, notify=False)
    await control.clock.advance(5)
    assert_control(control, ACTION_IDLE, 0)

    control.report(None, notify=False)
    control.report(49, source=SOC, notify=False)
    await control.coord.async_refresh()
    assert_status(control, "missing")
    assert_control(control, ACTION_IDLE, 0)

    control.coord.action_confirm_seconds = 0
    control.report(52, source=SOC)
    await settle(control)
    assert_control(control, ACTION_IDLE, 0)
    control.report(53, source=SOC)
    await settle(control)
    assert_control(control, ACTION_DISCHARGE, expected)
    control.report(49, source=SOC)
    await settle(control)
    assert_control(control, ACTION_IDLE, 0)

    await control.switch.async_turn_off()
    await settle(control)
    assert_status(control, "disabled")
    assert_control(control, ACTION_DISCHARGE, expected)


async def test_unscheduled_soc_above_target_stays_idle(target_control):
    control = target_control
    await control.switch.async_turn_on()
    await control.mode.async_select_option(MODE_MANUAL)
    await settle(control)
    assert_status(control, "ready")
    assert_control(control, ACTION_IDLE, 0)


@pytest.mark.parametrize("target_control", [{"soc": 32, "entities": {CONF_SOLAR_SURPLUS_ENTITY: SOLAR}}], indirect=True)
async def test_idle_refill_on_an_absolute_grid_setpoint(target_control):
    control = target_control
    await control.numbers["target_soc"].async_set_native_value(40)
    await control.switch.async_turn_on()
    await control.mode.async_select_option(MODE_MANUAL)

    for surplus_w in (4500, 1000, 0):
        control.report(surplus_w, source=SOLAR)
        await settle(control)
        # With net site load of -surplus, battery charge = metered grid + surplus.
        settled_grid_w = float(control.states[RAM].state)
        assert settled_grid_w <= 0
        assert settled_grid_w + surplus_w == min(control.coord.charge_power, surplus_w)
        assert control.coord.data.reserve_intervention == ("solar_refill" if surplus_w else "none")


@pytest.mark.parametrize("target_control", [{"soc": 32, "entities": {CONF_SOLAR_SURPLUS_ENTITY: SOLAR}}], indirect=True)
async def test_failed_refill_release_tracks_the_remaining_ram_command(target_control):
    control = target_control
    control.report(4500, source=SOLAR)
    await control.switch.async_turn_on()
    await control.mode.async_select_option(MODE_MANUAL)
    await settle(control)
    assert_control(control, ACTION_PV_CHARGE, -1500)

    service = control.coord.hass.services.async_call
    good_write = service.side_effect

    async def reject_ram(domain, name, data, **kwargs):
        if data.get("entity_id") == RAM:
            raise HomeAssistantError("RAM unavailable for writes")
        await good_write(domain, name, data, **kwargs)

    service.side_effect = reject_ram
    control.report(50, source=SOC)
    await settle(control)
    assert_control(control, ACTION_PV_CHARGE, -1500)
    assert control.coord.data.reserve_intervention == "solar_refill"

    control.states[RAM] = MockState("unknown")
    await settle(control)
    assert control.coord.data.target_setpoint is None
    assert control.coord.data.reserve_intervention == "none"
    assert control.coord.data.setpoint_calculation is None


@pytest.mark.parametrize("action", [ACTION_CHARGE, ACTION_PV_CHARGE])
@pytest.mark.parametrize("target_control", [{"entities": {CONF_SOLAR_SURPLUS_ENTITY: SOLAR}}], indirect=True)
async def test_explicit_slots_charge_past_target_until_max_soc(target_control, action):
    control = target_control
    await control.numbers["pv_charge_share"].async_set_native_value(50)
    await control.switch.async_turn_on()
    await control.mode.async_select_option(MODE_MANUAL)
    control.coord.set_hour_action(BASE.hour, action, BASE.date().isoformat())
    await settle(control)
    expected = -1000 if action == ACTION_PV_CHARGE else 3000
    assert_control(control, action, expected)

    if action == ACTION_PV_CHARGE:
        control.report(None)
        await settle(control)
        assert_status(control, "missing")
        assert_control(control, ACTION_PV_CHARGE, expected)

    control.report(control.numbers["max_soc"].native_value, source=SOC, notify=False)
    await control.clock.advance(5)
    assert_control(control, ACTION_IDLE, 0)


@pytest.mark.parametrize(("value", "unit", "status"), [
    (None, "W", "missing"), ("unknown", "W", "missing"), ("unavailable", "W", "missing"),
    ("bad", "W", "invalid"), ("nan", "W", "invalid"), ("inf", "W", "invalid"),
    ("1e308", "kW", "invalid"), ("0.625", "kWh", "invalid"),
])
async def test_meter_loss_pauses_a_charge_slot_and_recovers(target_control, value, unit, status):
    control = target_control
    await control.switch.async_turn_on()
    await control.mode.async_select_option(MODE_MANUAL)
    control.coord.set_hour_action(BASE.hour, ACTION_CHARGE, BASE.date().isoformat())
    await settle(control)
    assert_control(control, ACTION_CHARGE, 3000)

    control.coord.action_confirm_seconds = 30
    control.report(value, unit)
    await control.clock.drain()
    await control.clock.advance(1)
    assert_status(control, status)
    assert_control(control, ACTION_IDLE, 0)
    assert control.mode.current_option == MODE_MANUAL
    assert control.switch.is_on

    control.coord.action_confirm_seconds = 0
    control.report(-0.5, "kW")
    await settle(control)
    assert_status(control, "ready")
    assert_control(control, ACTION_CHARGE, 3000)


async def test_grid_meter_stales_without_an_event_and_uses_last_reported(target_control):
    control = target_control
    await control.switch.async_turn_on()
    await control.mode.async_select_option(MODE_FORCE_CHARGE)
    await settle(control)
    assert_control(control, ACTION_CHARGE, 3000)
    await control.clock.advance(100)
    # A repeated value advances last_reported without a state_changed event.
    control.states[GRID].last_reported = BASE + timedelta(seconds=100)
    await control.clock.advance(120)
    assert_status(control, "ready")
    assert_control(control, ACTION_CHARGE, 3000)

    control.coord.action_confirm_seconds = 30
    await control.clock.advance(5)
    assert_status(control, "stale")
    assert_control(control, ACTION_IDLE, 0)
    assert control.mode.current_option == MODE_FORCE_CHARGE
    assert control.switch.is_on

    control.coord.action_confirm_seconds = 0
    control.report(600)
    await settle(control)
    assert_status(control, "ready")
    assert_control(control, ACTION_CHARGE, 3000)

    control.report(None, notify=False)
    await control.clock.advance(5)
    assert_status(control, "missing")
    assert_control(control, ACTION_IDLE, 0)

    await control.switch.async_turn_off()
    await settle(control)
    assert_status(control, "disabled")
    assert_control(control, ACTION_CHARGE, 3000)


@pytest.mark.parametrize("watchdog", [False, True], ids=["off", "watchdog"])
async def test_off_and_watchdog_stop_active_grid_charge(target_control, watchdog):
    control = target_control
    await control.switch.async_turn_on()
    await control.mode.async_select_option(MODE_FORCE_CHARGE)
    await settle(control)
    assert_control(control, ACTION_CHARGE, 3000)

    if watchdog:
        control.report("unavailable", source=SOC, notify=False)
        await control.clock.advance(5)
    else:
        await control.mode.async_select_option(MODE_OFF)
        await control.clock.advance(1)
    assert control.mode.current_option == MODE_OFF
    assert_control(control, ACTION_IDLE, 0)

    control.report(70, source=SOC)
    control.report(1000)
    await settle(control)
    assert control.mode.current_option == MODE_OFF
    assert_control(control, ACTION_IDLE, 0)


@pytest.mark.parametrize("target_control", [{"restore": {
    "min_soc": "55", "target_soc_mode": "on", "target_soc": "65", "control_mode": MODE_FORCE_DISCHARGE,
}}], indirect=True)
async def test_restore_checks_soc_order_after_all_platforms_restore(target_control):
    control = target_control
    assert control.switch.is_on
    assert control.numbers["target_soc"].native_value == 65
    assert_status(control, "ready")
    assert_control(control, ACTION_IDLE, 0)
    control.report(70, source=SOC)
    await settle(control)
    assert_control(control, ACTION_DISCHARGE, -3000)


@pytest.mark.parametrize("target_control", [{"grid": False, "restore": {
    "target_soc": "50", "target_soc_mode": "on", "control_mode": MODE_FORCE_CHARGE,
}}], indirect=True)
async def test_restored_mode_fails_safe_if_grid_sensor_was_removed(target_control):
    control = target_control
    assert control.switch.is_on
    assert_status(control, "missing", None)
    assert_control(control, ACTION_IDLE, 0)


@pytest.mark.parametrize(
    ("target_control", "recovery"),
    [({"soc": 65, "restore": {
        "min_soc": "20", "max_soc": "90", "target_soc_mode": "on",
        "control_mode": MODE_FORCE_DISCHARGE, "target_soc": state,
    }}, recovery) for state, recovery in ((None, "set"), ("unavailable", "disable"), (None, "restore"))],
    indirect=["target_control"], ids=["missing-repair", "unavailable-disable", "late-restore"],
)
async def test_restored_reserve_waits_for_known_target(target_control, recovery):
    control = target_control
    assert control.switch.is_on
    assert_control(control, ACTION_IDLE, 0)
    assert_status(control, "invalid_bounds")
    await control.clock.advance(10)
    assert control.mode.current_option == MODE_FORCE_DISCHARGE
    assert_control(control, ACTION_IDLE, 0)
    assert all(value == 0 for value in writes(control.coord))

    await control.numbers["max_soc"].async_set_native_value(95)
    await settle(control)
    assert_status(control, "invalid_bounds")
    assert_control(control, ACTION_IDLE, 0)

    if recovery == "disable":
        await control.switch.async_turn_off()
        await settle(control)
        assert_status(control, "disabled")
        assert_control(control, ACTION_DISCHARGE, -3000)
        return

    target = control.numbers["target_soc"]
    if recovery == "set":
        await target.async_set_native_value(80)
    else:
        target.async_get_last_state = AsyncMock(return_value=MockState("80"))
        with patch.object(CoordinatorEntity, "async_added_to_hass", new_callable=AsyncMock):
            await target.async_added_to_hass()
    await settle(control)
    assert target.native_value == 80
    assert control.switch.is_on
    assert_status(control, "ready")
    assert_control(control, ACTION_IDLE, 0)
    assert all(value == 0 for value in writes(control.coord))

    control.report(85, source=SOC)
    await settle(control)
    assert_control(control, ACTION_DISCHARGE, -3000)


@pytest.mark.parametrize("target_control", [{"soc": 65, "restore": {
    "target_soc_mode": MockState("on", {"soc_settings": {"min_soc": 20, "target_soc": 80, "max_soc": 90}}),
    "target_soc": None, "control_mode": MODE_FORCE_DISCHARGE,
}}], indirect=True)
async def test_restore_recovers_missing_target_from_switch_settings(target_control):
    control = target_control
    assert control.switch.is_on
    assert_status(control, "ready")
    assert control.numbers["target_soc"].native_value == 80
    assert control.numbers["target_soc"].extra_state_attributes["value_confirmed"] is True
    assert control.switch.extra_state_attributes["soc_settings"] == {"min_soc": 20, "target_soc": 80, "max_soc": 90}
    assert_control(control, ACTION_IDLE, 0)
    assert all(value == 0 for value in writes(control.coord))

    control.report(85, source=SOC)
    await settle(control)
    assert_control(control, ACTION_DISCHARGE, -3000)


@pytest.mark.parametrize("target_control", [{"soc": 65, "restore": {
    "target_soc": MockState("50", {"value_confirmed": False}),
    "target_soc_mode": MockState("on", {"soc_settings": {"min_soc": 20, "max_soc": 90}}),
    "control_mode": MODE_FORCE_DISCHARGE,
}}], indirect=True)
async def test_restarting_with_unconfirmed_target_keeps_reserve_held(target_control):
    control = target_control
    target = control.numbers["target_soc"]
    assert control.switch.is_on
    assert target.native_value == 50
    assert target.extra_state_attributes["value_confirmed"] is False
    assert "target_soc" not in control.switch.extra_state_attributes["soc_settings"]
    await control.clock.advance(5)
    assert_status(control, "invalid_bounds")
    assert_control(control, ACTION_IDLE, 0)
    assert all(value == 0 for value in writes(control.coord))

    await target.async_set_native_value(50)
    await settle(control)
    assert target.extra_state_attributes["value_confirmed"] is True
    assert control.switch.extra_state_attributes["soc_settings"]["target_soc"] == 50
    assert_status(control, "ready")
    assert_control(control, ACTION_DISCHARGE, -3000)


async def test_reconfiguring_grid_source_drops_old_sensor_reading(target_control):
    control = target_control
    await control.switch.async_turn_on()
    await control.mode.async_select_option(MODE_FORCE_CHARGE)
    await settle(control)
    assert_control(control, ACTION_CHARGE, 3000)

    replacement = "sensor.replacement_grid_power"
    control.coord.update_entity_references({**control.entry.data, "grid_power_entity": replacement})
    await settle(control)
    assert_status(control, "missing", replacement)
    assert_control(control, ACTION_IDLE, 0)
    control.report(900)
    await settle(control)
    assert_status(control, "missing", replacement)
    assert_control(control, ACTION_IDLE, 0)
    control.report(-0.9, "kW", source=replacement)
    await settle(control)
    assert_status(control, "ready", replacement)
    assert_control(control, ACTION_CHARGE, 3000)


@pytest.mark.parametrize("target_control", [{"entities": {CONF_BATTERY_POWER_ENTITY: BATTERY}}], indirect=True)
async def test_no_ram_write_when_configured_and_device_ranges_are_disjoint(target_control):
    control = target_control
    control.coord.max_grid_setpoint = 1000
    control.coord.peak_import_limit = 4000
    control.states[RAM] = MockState("2000", {"min": 2000, "max": 5000})
    control.report(6000, notify=False)
    control.report(0, source=BATTERY, notify=False)
    control.coord.hass.services.async_call.reset_mock()
    await control.switch.async_turn_on()
    await control.mode.async_select_option(MODE_MANUAL)
    await settle(control)

    assert writes(control.coord) == []
    assert_control(control, ACTION_IDLE, 2000)
    assert control.coord.data.peak_control_reason == "setpoint_bounds"
    assert control.coord.data.reserve_intervention == "none"


@pytest.mark.parametrize("target_control", [{"entities": {CONF_BATTERY_POWER_ENTITY: BATTERY}}], indirect=True)
@pytest.mark.parametrize("stop", ["off", "watchdog", "shutdown"])
async def test_reserve_release_restores_signed_idle_outside_active_range(target_control, stop):
    control = target_control
    control.coord.min_grid_setpoint = 0
    control.coord.peak_import_limit = 4000
    await control.numbers["idle_setpoint"].async_set_native_value(-400)
    control.report(6000, notify=False)
    control.report(0, source=BATTERY, notify=False)
    await control.switch.async_turn_on()
    await control.mode.async_select_option(MODE_MANUAL)
    await settle(control)
    assert_control(control, ACTION_DISCHARGE, 4000)

    if stop == "shutdown":
        await control.coord.async_shutdown()
    else:
        if stop == "watchdog":
            control.report("unavailable", source=SOC, notify=False)
        else:
            await control.mode.async_select_option(MODE_OFF)
        await settle(control)
        assert control.coord.data.target_setpoint == -400
    assert float(control.states[RAM].state) == float(control.states[PERMANENT].state) == -400


@pytest.mark.parametrize("target_control", [{
    "soc": 20, "entities": {CONF_BATTERY_POWER_ENTITY: BATTERY, CONF_SOLAR_SURPLUS_ENTITY: SOLAR},
}], indirect=True)
@pytest.mark.parametrize(("source", "watts"), [(SOLAR, 0), (SOLAR, 500), (SOLAR, None), (GRID, 1500)])
async def test_solar_loss_precedes_next_grid_battery_pair_at_min(target_control, source, watts):
    control = target_control
    control.coord.charge_power = 1000
    control.coord.peak_import_limit = 4000
    control.report(2500, source=SOLAR, notify=False)
    control.report(0, source=BATTERY, notify=False)
    control.report(-2500, notify=False)
    await control.switch.async_turn_on()
    await control.mode.async_select_option(MODE_MANUAL)
    await settle(control)
    assert_control(control, ACTION_PV_CHARGE, -1500)

    await control.clock.advance(3)
    control.report(watts, source=source)
    await settle(control)
    assert_control(control, ACTION_PV_CHARGE if source == SOLAR and watts else ACTION_IDLE, 0)
    assert control.coord.data.peak_control_status == "monitoring_only"


@pytest.mark.parametrize("target_control", [{
    "soc": 20, "entities": {CONF_BATTERY_POWER_ENTITY: BATTERY, CONF_SOLAR_SURPLUS_ENTITY: SOLAR},
}], indirect=True)
async def test_replacing_a_meter_cannot_reopen_older_solar_evidence(target_control):
    control = target_control
    replacement = "sensor.replacement_battery_power"
    control.coord.charge_power = 1000
    control.report(2500, source=SOLAR, notify=False)
    await control.clock.advance(7)
    control.report(0, notify=False)
    control.report(0, source=BATTERY, notify=False)
    control.report(2500, source=replacement, notify=False)
    await control.switch.async_turn_on()
    await control.mode.async_select_option(MODE_MANUAL)
    await settle(control)
    assert_control(control, ACTION_IDLE, 0)

    # A different battery sensor offers a conflicting value at the accepted acquisition time.
    control.coord.update_entity_references({**control.entry.data, CONF_BATTERY_POWER_ENTITY: replacement})
    await settle(control)
    assert_control(control, ACTION_IDLE, 0)
    await control.clock.advance(7)
    control.report(0, source=replacement, notify=False)
    control.report(-1500, notify=False)
    await settle(control)
    assert_control(control, ACTION_PV_CHARGE, -500)
    control.report(None, source=replacement)
    await settle(control)
    assert_control(control, ACTION_IDLE, 0)
    assert control.coord.data.reserve_intervention == "none"


@pytest.mark.parametrize("target_control", [{"soc": 20, "entities": {CONF_SOLAR_SURPLUS_ENTITY: SOLAR}}], indirect=True)
@pytest.mark.parametrize("source", [SOLAR, "sensor.replacement_solar"])
async def test_solar_seen_before_enable_cannot_increase_at_the_same_time(target_control, source):
    control = target_control
    control.coord.charge_power = 1000
    control.report(500, source=SOLAR)
    await settle(control)
    control.report(2500, source=source, notify=False)
    if source != SOLAR:
        control.coord.update_entity_references({**control.entry.data, CONF_SOLAR_SURPLUS_ENTITY: source})
    await control.switch.async_turn_on()
    await control.mode.async_select_option(MODE_MANUAL)
    await settle(control)
    assert_control(control, ACTION_PV_CHARGE, 0)
    await control.clock.advance(7)
    control.report(2500, source=source)
    await settle(control)
    assert_control(control, ACTION_PV_CHARGE, -1500)


@pytest.mark.parametrize("target_control", [{
    "soc": 20, "entities": {CONF_BATTERY_POWER_ENTITY: BATTERY, CONF_SOLAR_SURPLUS_ENTITY: SOLAR},
}], indirect=True)
@pytest.mark.parametrize(("source", "watts"), [(GRID, 0), (BATTERY, -2500), (SOLAR, 0), (SOLAR, None)])
async def test_disputed_acquisition_cannot_reopen_reserve_export(target_control, source, watts):
    control = target_control
    control.coord.charge_power = 1000
    control.report(2500, source=SOLAR, notify=False)
    control.report(-2500, notify=False)
    control.report(0, source=BATTERY, notify=False)
    await control.switch.async_turn_on()
    await control.mode.async_select_option(MODE_MANUAL)
    await settle(control)
    assert_control(control, ACTION_PV_CHARGE, -1500)

    # The site either reports no export or battery-powered export. The solar
    # meter can also correct its own optimistic report without advancing time.
    control.report(watts, source=source, notify=False)
    await settle(control)
    assert_control(control, ACTION_IDLE, 0)
    control.report(None, source=BATTERY if source != BATTERY else GRID, notify=False)
    control.report(2500, source=SOLAR, notify=False)
    await settle(control)
    assert_control(control, ACTION_IDLE, 0)
    await control.clock.advance(7)
    control.report(2500, source=SOLAR, notify=False)
    await settle(control)
    assert_control(control, ACTION_PV_CHARGE, -1500)


@pytest.mark.parametrize("idle", [-500, 500], ids=["reserve-off", "meter-loss-watchdog"])
async def test_signed_idle_setpoint_holds_safe_ram_until_off(target_control, idle):
    control = target_control
    await control.numbers["idle_setpoint"].async_set_native_value(idle)
    await control.numbers["setpoint_deadband"].async_set_native_value(1000)
    await control.switch.async_turn_on()
    await control.mode.async_select_option(MODE_MANUAL)
    await settle(control)
    assert_control(control, ACTION_IDLE, idle)
    assert float(control.states[PERMANENT].state) == idle

    await control.clock.advance(1)
    calls = control.coord.hass.services.async_call
    calls.reset_mock()
    if idle < 0:
        control.report(50, source=SOC, notify=False)
        status = "ready"
    else:
        control.report(None, notify=False)
        status = "missing"
    await control.coord.async_refresh()
    assert_status(control, status)
    assert_control(control, ACTION_IDLE, 0)
    assert writes(control.coord) == [0]
    # Keep the neutral RAM override alive without rewriting the permanent fallback.
    await control.clock.advance(4.99)
    assert writes(control.coord) == [0]
    await control.clock.advance(0.01)
    assert writes(control.coord) == [0, 0]
    assert not writes(control.coord, PERMANENT)

    if idle < 0:
        await control.mode.async_select_option(MODE_OFF)
        await control.clock.advance(1)
    else:
        control.report("unavailable", source=SOC, notify=False)
        await control.clock.advance(5)
    assert control.mode.current_option == MODE_OFF
    assert_control(control, ACTION_IDLE, idle)
    assert writes(control.coord) == [0, 0, idle]
    assert float(control.states[PERMANENT].state) == idle
    await control.clock.advance(10)
    assert writes(control.coord) == [0, 0, idle]
    assert not writes(control.coord, PERMANENT)


@pytest.mark.parametrize(
    ("target_control", "mode"),
    [({"restore": {"min_soc": "55", "target_soc_mode": "on", "control_mode": mode}}, mode)
     for mode in (MODE_FORCE_CHARGE, MODE_FORCE_DISCHARGE)],
    indirect=["target_control"], ids=["repair", "disable"],
)
async def test_invalid_restored_bounds_hold_intent_and_suppress_active_writes(target_control, mode):
    control = target_control
    assert control.numbers["min_soc"].native_value == 55
    assert control.numbers["target_soc"].native_value == 50
    assert control.switch.is_on
    assert_status(control, "invalid_bounds")
    await control.clock.advance(10)
    assert control.mode.current_option == mode
    assert_control(control, ACTION_IDLE, 0)
    assert all(value == 0 for value in writes(control.coord))

    if mode == MODE_FORCE_CHARGE:
        await control.numbers["target_soc"].async_set_native_value(57)
        await settle(control)
        assert control.switch.is_on
        assert_status(control, "ready")
        assert_control(control, ACTION_CHARGE, 3000)
    else:
        await control.switch.async_turn_off()
        await settle(control)
        assert_status(control, "disabled")
        assert_control(control, ACTION_DISCHARGE, -3000)


@pytest.mark.parametrize("target_control", [{"soc": 40}], indirect=True)
async def test_grid_import_cannot_be_used_as_solar_surplus_at_reserve(target_control):
    control = target_control
    await control.numbers["pv_charge_share"].async_set_native_value(25)
    await control.switch.async_turn_on()
    control.report(2000)
    control.coord.update_entity_references({**control.entry.data, CONF_SOLAR_SURPLUS_ENTITY: GRID})
    await control.mode.async_select_option(MODE_MANUAL)
    control.coord.set_hour_action(BASE.hour, ACTION_PV_CHARGE, BASE.date().isoformat())
    await settle(control)

    assert control.coord.data.target_setpoint == 0
    assert float(control.states[RAM].state) == 0
    assert all(value == 0 for value in writes(control.coord))


async def test_future_grid_report_cannot_authorize_charging(target_control):
    control = target_control
    control.states[GRID].last_reported = BASE + timedelta(seconds=30)
    await control.switch.async_turn_on()
    await control.mode.async_select_option(MODE_FORCE_CHARGE)
    await settle(control)
    assert control.switch.extra_state_attributes["status"] != "ready"
    assert_control(control, ACTION_IDLE, 0)
    assert all(value == 0 for value in writes(control.coord))

    control.report(600)
    await settle(control)
    assert_status(control, "ready")
    assert_control(control, ACTION_CHARGE, 3000)


@pytest.mark.parametrize("target_control", [{
    "entities": {CONF_BATTERY_POWER_ENTITY: BATTERY},
}], indirect=True)
async def test_discharge_feedback_can_continue_without_grid_meter_and_cannot_import(target_control):
    control = target_control
    feedback = VictronCCSwitch(control.coord, control.entry, next(
        desc for desc in SWITCHES if desc.key == "battery_power_control_enabled"
    ))
    feedback.async_write_ha_state = MagicMock()
    control.report(-2500, source=BATTERY)
    await feedback.async_turn_on()
    await control.switch.async_turn_on()
    await control.mode.async_select_option(MODE_MANUAL)
    control.coord.set_hour_action(BASE.hour, ACTION_DISCHARGE, BASE.date().isoformat())
    await settle(control)
    assert_control(control, ACTION_DISCHARGE, -3000)

    await control.clock.advance(5)
    control.report(None, notify=False)
    control.report(-2, "kW", source=BATTERY, notify=False)
    await control.clock.advance(5)
    assert_status(control, "missing")
    assert_control(control, ACTION_DISCHARGE, -4000)

    await control.clock.advance(5)
    control.report(-9, "kW", source=BATTERY, notify=False)
    await control.clock.advance(5)
    assert_status(control, "missing")
    assert control.coord.data.target_setpoint <= 0
    assert float(control.states[RAM].state) <= 0
    assert all(value <= 0 for value in writes(control.coord))
