"""Rehearse the release safety gate against HA and the isolated GX broker."""

import asyncio
import json
import os
from datetime import timedelta
from time import monotonic

import pytest
from homeassistant.components.repairs import repairs_flow_manager
from homeassistant.core import Context
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.restore_state import RestoreStateData
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from custom_components.victron_charge_control.const import DOMAIN
from custom_components.victron_charge_control.diagnostics import async_get_config_entry_diagnostics
from dev.gx.emulator import Emulator
from dev.gx.tests.test_protocol import RAM, connection, drop, eventually, traffic

from .test_gx_actions import MODE, OPTIMIZED, status
from .test_gx_flow import controller_hass as controller_hass, controller_instance, gx as gx
from .test_gx_migration import bind, patch_store as patch_store, upgrade
from .test_gx_replay import ACTION, HOLD, record_gx, select_mode, slot_hour as slot_hour, start, switch
from .test_gx_telemetry import SENSOR

PERMANENT = "settings/0/Settings/CGwacs/AcPowerSetPoint"
FEED_IN = "settings/0/Settings/CGwacs/MaxFeedInPower"
PRICE_STATUS = "sensor.victron_charge_control_grid_feed_in_status"
pytestmark = pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)


@pytest.fixture
async def trace(gx):
    """Timestamp writes and relevant readbacks in a single subscription."""
    def timestamp(op, path, value):
        return op, path, value, monotonic()

    topics = ["W/#", *(f"N/aabbccddeeff/{path}" for path in (PERMANENT, FEED_IN, RAM))]
    async with record_gx(gx, topics, timestamp) as frames:
        yield frames


async def wait_for_status(hass, ready, *, timeout=10):
    last = None
    try:
        async with asyncio.timeout(timeout):
            while True:
                last = await status(hass)
                if ready(last):
                    return last
                await asyncio.sleep(0.05)
    except TimeoutError:
        pytest.fail(f"Timed out after {timeout}s. Last GX status was {last!r}")


def settings_writes(trace):
    return [(path, value) for op, path, value, _ in trace if op == "W"]


def assert_idle_before_ram(trace, idle):
    match = next(t for op, path, value, t in trace if (op, path, value) == ("N", PERMANENT, idle))
    reset = next(t for op, path, _, t in trace if (op, path) == ("W", RAM))
    assert match < reset


async def change_gx_setting(gx, trace, target, setting):
    """Confirm the simulated edit is the only write while control is inactive."""
    async with connection(gx, "change-setting") as client:
        client.publish(f"W/aabbccddeeff/{target}", json.dumps({"value": setting}))
        await eventually(lambda: any(
            (op, path, value) == ("N", target, setting) for op, path, value, _ in trace
        ))
    assert settings_writes(trace) == [(target, setting)]
    trace.clear()


async def stop_charge_during_price_outage(hass, gx, trace, limit=0):
    """Confirm active settings before blocking cleanup and saving the stop."""
    if limit:
        # Start with a matched limit to avoid a second flash correction during setup.
        await change_gx_setting(gx, trace, FEED_IN, limit)
    hass.states.async_set("sensor.sell", "-1", {"unit_of_measurement": "ct/kWh"})
    await start(hass, gx, epex_export_entity="sensor.sell")
    await switch(hass, "grid_feed_in_control", True)
    await switch(hass, "control_dc_coupled_feed_in", True)
    for key, value in (("idle_setpoint", -500), ("reduced_max_grid_feed_in", limit)):
        await hass.services.async_call("number", "set_value", {
            "entity_id": f"number.victron_charge_control_{key}", "value": value,
        }, blocking=True)
    await select_mode(hass, "force_charge")
    active = await wait_for_status(
        hass, lambda state: state["commands"].get("ram", {}).get("state") == "confirmed",
    )
    assert active["observed"]["feed_in"] == limit
    assert active["observed"]["permanent"] == -limit
    assert active["observed"]["ram"] == 3000
    assert active["commands"]["permanent"]["state"] == "confirmed"
    if not limit:
        assert active["commands"]["feed_in"]["state"] == "confirmed"
    await eventually(lambda: (RAM, 3000) in settings_writes(trace))
    assert settings_writes(trace) == ([] if limit else [(FEED_IN, 0)]) + [(PERMANENT, -limit), (RAM, 3000)]
    trace.clear()
    hass.states.async_set("sensor.sell", "unavailable")
    await eventually(lambda: hass.states.is_state(PRICE_STATUS, "Price unavailable"))
    await gx.control(dess=True)
    stopped = await wait_for_status(
        hass, lambda state: state["latched"] and "Dynamic ESS enabled" in state["conflicts"],
    )
    assert stopped["mode"] == "off" and stopped["cleanup"] == ["permanent", "ram"]
    assert settings_writes(trace) == []
    await RestoreStateData.async_save_persistent_states(hass)
    return stopped


@pytest.mark.parametrize("outage", ["uninterrupted", "restart", "while_off", "reenabled"])
async def test_negative_idle_cleanup_during_price_outage(gx, tmp_path, unused_tcp_port, trace, outage):
    async def check_cleanup(hass):
        cleaned = await wait_for_status(hass, lambda state: not state["cleanup"])
        assert cleaned["latched"] and cleaned["mode"] == "off"
        assert cleaned["last_watchdog"] == stopped["last_watchdog"]
        assert cleaned["settings"]["idle"] == -500
        await eventually(lambda: any(path == RAM for path, _ in settings_writes(trace)))
        assert settings_writes(trace) == [(RAM, 0)]
        if outage != "uninterrupted":
            assert_idle_before_ram(trace, 0)
        assert hass.states.is_state(PRICE_STATUS, "Price unavailable")
        assert cleaned["observed"]["feed_in"] == 5000
        assert cleaned["observed"]["permanent"] == cleaned["observed"]["ram"] == 0
        assert cleaned["commands"]["ram"]["state"] == "confirmed"
        operator = Context(user_id=(await hass.auth.async_create_user("Operator")).id)
        await hass.services.async_call(
            DOMAIN, "release_gx_stop", {"stop_id": cleaned["stop_id"]}, context=operator, blocking=True,
        )
        released = await status(hass)
        assert not released["latched"] and released["mode"] == "off"
        assert settings_writes(trace) == [(RAM, 0)]

    async with controller_instance(tmp_path, unused_tcp_port) as hass:
        stopped = await stop_charge_during_price_outage(hass, gx, trace)
        [entry] = hass.config_entries.async_entries(DOMAIN)
        if outage == "uninterrupted":
            await change_gx_setting(gx, trace, FEED_IN, 5000)
            await gx.control(dess=False)
            await check_cleanup(hass)
            return

    await change_gx_setting(gx, trace, FEED_IN, 5000)
    if outage == "restart":
        await gx.control(dess=False)
    async with controller_instance(tmp_path, unused_tcp_port) as hass:
        if outage != "reenabled":
            price = "5" if outage == "while_off" else "unavailable"
            hass.states.async_set("sensor.sell", price, {"unit_of_measurement": "ct/kWh"})
        assert await hass.config_entries.async_setup(entry.entry_id)
        if outage != "restart":
            assert (await status(hass))["cleanup"] == stopped["cleanup"]
            assert settings_writes(trace) == []
            if outage == "while_off":
                hass.states.async_set("sensor.sell", "unavailable")
                await eventually(lambda: hass.states.is_state(PRICE_STATUS, "Price unavailable"))
            else:
                # The price entity is still absent. A switch edit must take effect
                # before the next GX report, even during HA's refresh cooldown.
                await switch(hass, "grid_feed_in_control", False)
                await eventually(lambda: hass.states.is_state(PRICE_STATUS, "default"))
                await switch(hass, "grid_feed_in_control", True)
                assert hass.states.is_state("switch.victron_charge_control_grid_feed_in_control", "on")
            await gx.control(dess=False)
        await check_cleanup(hass)


@pytest.mark.parametrize("current, idle", [(-1, -400), (200, -200), (-2, 0), (None, 0)])
async def test_restored_idle_uses_tighter_verified_limit(
    gx, tmp_path, unused_tcp_port, trace, monkeypatch, current, idle,
):
    """Only −1 is unlimited. An invalid or missing limit cannot authorize export."""
    async with controller_instance(tmp_path, unused_tcp_port) as hass:
        await stop_charge_during_price_outage(hass, gx, trace, limit=400)
        [entry] = hass.config_entries.async_entries(DOMAIN)

    if current is None:
        # Keep the setting silent through the full publish and any targeted reads.
        report = Emulator.report

        def without_limit(device, path):
            if path != FEED_IN:
                report(device, path)

        monkeypatch.setattr(Emulator, "report", without_limit)
        assert settings_writes(trace) == []
    else:
        await change_gx_setting(gx, trace, FEED_IN, current)
    await gx.control(dess=False, write_mode="delay")
    async with controller_instance(tmp_path, unused_tcp_port) as hass:
        hass.states.async_set("sensor.sell", "unavailable")
        assert await hass.config_entries.async_setup(entry.entry_id)
        cleaned = await wait_for_status(hass, lambda state: not state["cleanup"])
        assert cleaned["latched"] and cleaned["mode"] == "off"
        assert cleaned["settings"]["idle"] == -500
        if current is None:
            assert cleaned["capabilities"]["feed_in"] == "missing"
        assert cleaned["observed"]["permanent"] == cleaned["observed"]["ram"] == idle
        assert cleaned["commands"]["ram"]["state"] == "confirmed"
        await eventually(lambda: (RAM, idle) in settings_writes(trace))
        expected = [] if idle == -400 else [(PERMANENT, idle)]
        assert settings_writes(trace) == expected + [(RAM, idle)]
        assert_idle_before_ram(trace, idle)


async def test_restored_cleanup_waits_for_ownership_and_rechecks_price(gx, tmp_path, unused_tcp_port, trace):
    async with controller_instance(tmp_path, unused_tcp_port) as hass:
        await stop_charge_during_price_outage(hass, gx, trace)
        [entry] = hass.config_entries.async_entries(DOMAIN)

    await change_gx_setting(gx, trace, FEED_IN, 5000)
    await change_gx_setting(gx, trace, RAM, 750)
    await gx.control(dess=False)
    async with controller_instance(tmp_path, unused_tcp_port) as hass:
        hass.states.async_set("sensor.sell", "unavailable")
        assert await hass.config_entries.async_setup(entry.entry_id)
        blocked = await status(hass)
        assert blocked["blocker"] == "RAM setpoint ownership uncertain"
        assert blocked["cleanup"] == ["permanent", "ram"] and blocked["latched"]
        hass.states.async_set("sensor.sell", "5", {"unit_of_measurement": "ct/kWh"})
        await eventually(lambda: hass.states.is_state(PRICE_STATUS, "default"))
        assert settings_writes(trace) == []
        # The competing override disappears only now, after the price has recovered.
        await gx.control(restart=True)
        cleaned = await wait_for_status(hass, lambda state: not state["cleanup"])
        assert cleaned["latched"] and cleaned["mode"] == "off"
        assert cleaned["commands"]["permanent"]["state"] == "confirmed"
        assert cleaned["commands"]["ram"]["state"] == "confirmed"
        await eventually(lambda: any(path == RAM for path, _ in settings_writes(trace)))
        assert settings_writes(trace) == [(PERMANENT, -500), (RAM, -500)]
        assert_idle_before_ram(trace, -500)


async def test_migrated_auto_stop_and_separate_resume(gx, tmp_path, unused_tcp_port, slot_hour, trace):
    await gx.control(phase_loss=True)
    async with controller_instance(tmp_path, unused_tcp_port) as hass:
        entry = await upgrade(hass, gx)
        await hass.services.async_call(DOMAIN, "set_hour_action", {
            "hour": slot_hour, "action": "charge",
        }, blocking=True)
        await bind(hass, gx, entry, choices={"grid_source": "phases", "phase_count": "3"})
        migrated = await status(hass)
        assert not migrated["migration_pending"] and migrated["resume_mode"] == "auto"
        assert migrated["observed"]["permanent"] == 50
        assert hass.states.is_state(MODE, "off")
        assert hass.states.is_state(SENSOR + "grid_power", "unavailable")
        assert not any(path.startswith("W/") for _, path in traffic(gx))
        await gx.control(phase_loss=False)
        await eventually(lambda: not hass.states.is_state(SENSOR + "grid_power", "unavailable"))
        assert (await status(hass))["measured"]["grid_power"] == 300

        await hass.services.async_call("number", "set_value", {
            "entity_id": "number.victron_charge_control_charge_power", "value": 6500,
        }, blocking=True)
        await switch(hass, "disable_discharge", True)
        await gx.control(write_mode="delay")
        manager = repairs_flow_manager(hass)
        form = await manager.async_init(DOMAIN, context={"issue_id": f"gx_resume_{entry.entry_id}"})
        result = await manager.async_configure(form["flow_id"], {"resume": True})
        assert result["type"] == "create_entry"
        await eventually(lambda: (RAM, 5000) in settings_writes(trace))
        assert hass.states.is_state(ACTION, "charge")
        assert hass.states.is_state(MODE, "auto")
        assert (await status(hass))["settings"]["charge_power"] == 6500
        async with asyncio.timeout(8):
            while settings_writes(trace).count((RAM, 5000)) < 2 or settings_writes(trace).count((HOLD, 0)) < 2:
                await asyncio.sleep(0.02)
        assert sorted(settings_writes(trace)) == sorted([(PERMANENT, 0)] + [(RAM, 5000), (HOLD, 0)] * 2)
        sent = next(t for op, path, _, t in trace if op == "W" and path == PERMANENT)
        match = next(t for op, path, value, t in trace if (op, path, value) == ("N", PERMANENT, 0))
        first, refresh = [t for op, path, _, t in trace if op == "W" and path == RAM]
        assert match - sent >= 0.5
        assert match < first
        assert 4.5 <= refresh - first <= 6.5
        await gx.control(write_mode="normal")
        active = await status(hass)
        assert active["observed"]["hold"] == 0
        assert active["observed"]["ram"] == 5000
        observer = next(sender for sender, _ in reversed(traffic(gx)) if sender.startswith("vcc-"))
        await drop(gx, observer)
        await eventually(lambda: hass.states.is_state(MODE, "off"))
        stopped = await status(hass)
        assert stopped["latched"] and stopped["cleanup"] == ["permanent", "ram", "hold"]
        assert stopped["previous_mode"] == "auto"
        await gx.control(dess=True)
        await RestoreStateData.async_save_persistent_states(hass)

    async with controller_instance(tmp_path, unused_tcp_port) as hass:
        hass.states.async_set("sensor.epex_spot", "5", {"unit_of_measurement": "ct/kWh"})
        [fresh] = hass.config_entries.async_entries(DOMAIN)
        assert fresh.entry_id == entry.entry_id
        assert await async_setup_component(hass, "select", {})
        auto = {"entity_id": MODE, "option": "auto"}
        assert await async_setup_component(hass, "automation", {
            "automation": [{
                "alias": "Select Auto",
                "triggers": [{"trigger": "event", "event_type": "attempt_auto"}],
                "actions": [{"action": "select.select_option", "data": auto}],
            }],
        })

        async def automated_auto():
            previous = hass.states.get("automation.select_auto").attributes["last_triggered"]
            await hass.services.async_call(
                "automation", "trigger", {"entity_id": "automation.select_auto"}, blocking=True,
            )
            assert hass.states.get("automation.select_auto").attributes["last_triggered"] != previous

        # Exercise the automation both during startup and once the entity is live.
        await automated_auto()
        offline = (await async_get_config_entry_diagnostics(hass, fresh))["status"]
        assert not offline["connected"] and offline["mode"] == "off"
        assert offline["latched"] and offline["cleanup"] == stopped["cleanup"]
        assert await hass.config_entries.async_setup(entry.entry_id)
        restored = await status(hass)
        assert restored["latched"] and restored["cleanup"] == stopped["cleanup"]
        assert restored["last_watchdog"] == stopped["last_watchdog"]
        assert "Dynamic ESS enabled" in restored["conflicts"]
        assert restored["observed"]["hold"] == 0 and restored["observed"]["ram"] == 5000
        await automated_auto()
        assert hass.states.is_state(MODE, "off")
        await asyncio.sleep(5.2)
        assert len(settings_writes(trace)) == 5
        await gx.control(dess=False)
        await eventually(lambda: len(settings_writes(trace)) >= 7)
        cleaned = await wait_for_status(hass, lambda state: not state["cleanup"], timeout=5)
        assert sorted(settings_writes(trace)[5:]) == sorted([(RAM, 0), (HOLD, -1)])
        assert cleaned["observed"]["ram"] == 0 and cleaned["observed"]["hold"] == -1
        assert cleaned["latched"] and cleaned["mode"] == "off"
        with pytest.raises(ServiceValidationError):
            await hass.services.async_call(
                "select", "select_option", auto, context=Context(parent_id="automation"), blocking=True,
            )
        operator = Context(user_id=(await hass.auth.async_create_user("Operator")).id)
        await hass.services.async_call(
            DOMAIN, "release_gx_stop", {"stop_id": cleaned["stop_id"]}, context=operator, blocking=True,
        )
        released = await status(hass)
        assert not released["latched"] and released["mode"] == "off"
        assert len(settings_writes(trace)) == 7
        await hass.services.async_call("select", "select_option", auto, context=operator, blocking=True)
        assert hass.states.is_state(MODE, "auto")
        await eventually(lambda: len(settings_writes(trace)) >= 9)
        await eventually(lambda: sum(path.startswith("W/") for _, path in traffic(gx)) >= 9)
        assert sorted(settings_writes(trace)[7:]) == sorted([(RAM, 5000), (HOLD, 0)])
        assert [path for _, path in traffic(gx) if path.startswith("W/")] == [
            f"W/aabbccddeeff/{path}" for path, _ in settings_writes(trace)
        ]


async def test_schedule_and_reconnection_soak(gx, controller_hass, monkeypatch):
    """Advance the local schedule clock while MQTT and the watchdog run in real time."""
    hass = controller_hass
    now = dt_util.now().replace(hour=8, minute=0, second=0, microsecond=0)
    monkeypatch.setattr(dt_util, "now", lambda time_zone=None: now)
    await start(hass, gx)
    [entry] = hass.config_entries.async_entries(DOMAIN)
    operator = Context(user_id=(await hass.auth.async_create_user("Operator")).id)

    async def expect_ram(watts):
        await wait_for_status(
            hass,
            lambda state: state["observed"]["ram"] == watts
            and state["commands"].get("ram", {}).get("state") == "confirmed",
            timeout=8,
        )

    async def release():
        current = await wait_for_status(
            hass, lambda state: state["connected"] and not state["cleanup"] and not state["blocker"],
        )
        assert current["latched"] and current["mode"] == "off"
        assert current["observed"]["ram"] == 0
        await hass.services.async_call(
            DOMAIN, "release_gx_stop", {"stop_id": current["stop_id"]}, context=operator, blocking=True,
        )
        assert hass.states.is_state(MODE, "off")

    for cycle in range(max(2, int(os.environ.get("VCC_GX_SOAK_CYCLES", "2")))):
        gx.trace.clear()  # Bound the broker log even for a long local soak.
        then = now + timedelta(hours=1)
        await hass.services.async_call(DOMAIN, "set_hour_action", {
            "hour": then.hour, "date": then.date().isoformat(), "action": "charge",
        }, blocking=True)
        await select_mode(hass, "manual")
        await expect_ram(0)
        assert hass.states.is_state(ACTION, "idle")
        now = then
        await gx.control(soc=60)
        await expect_ram(3000)
        assert hass.states.is_state(ACTION, "charge")

        await gx.control(mqtt_outage=True)
        await eventually(lambda: hass.states.is_state(MODE, "off"))
        stopped = await status(hass)
        assert stopped["latched"] and not stopped["connected"]
        await gx.control(mqtt_outage=False)
        if cycle % 2:
            # Exercise automatic reconnect as well as a cold entry reload.
            await wait_for_status(hass, lambda state: state["connected"])
        assert await hass.config_entries.async_reload(entry.entry_id)
        assert (await status(hass))["last_watchdog"] == stopped["last_watchdog"]
        await release()
        await select_mode(hass, "manual")
        await expect_ram(3000)

        await gx.control(restart=True)
        await eventually(lambda: hass.states.is_state(MODE, "off"))
        await release()
        now += timedelta(hours=1)
        topics = [path for _, path in traffic(gx) if path.startswith("W/")]
        expected = [f"W/aabbccddeeff/{PERMANENT}"] if cycle == 0 else []
        # Idle, charge, cleanup, resumed charge, cleanup.
        assert topics == expected + [f"W/aabbccddeeff/{RAM}"] * 5
