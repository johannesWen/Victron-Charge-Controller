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
from dev.gx.tests.test_protocol import RAM, connection, drop, eventually, traffic

from .test_gx_actions import MODE, OPTIMIZED, status
from .test_gx_flow import controller_hass as controller_hass, controller_instance, gx as gx
from .test_gx_migration import bind, patch_store as patch_store, upgrade
from .test_gx_replay import ACTION, HOLD, select_mode, slot_hour as slot_hour, start, switch
from .test_gx_telemetry import SENSOR

PERMANENT = "settings/0/Settings/CGwacs/AcPowerSetPoint"
pytestmark = pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)


@pytest.fixture
async def trace(gx):
    """Timestamp incoming writes and Idle reports in a single subscription."""
    frames = []
    subscribed = asyncio.Event()
    loop = asyncio.get_running_loop()

    def record(client, userdata, message):
        op, _, path = message.topic.split("/", 2)
        value = json.loads(message.payload)["value"]
        loop.call_soon_threadsafe(frames.append, (op, path, value, monotonic()))

    async with connection(gx, "gate-recorder") as recorder:
        recorder.on_subscribe = lambda *_: loop.call_soon_threadsafe(subscribed.set)
        recorder.on_message = record
        recorder.subscribe([("W/#", 0), (f"N/aabbccddeeff/{PERMANENT}", 0)])
        await asyncio.wait_for(subscribed.wait(), 2)
        yield frames


async def test_migrated_auto_stop_and_separate_resume(gx, tmp_path, unused_tcp_port, slot_hour, trace):
    def writes():
        return [(path, value) for op, path, value, _ in trace if op == "W"]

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
        await eventually(lambda: (RAM, 5000) in writes())
        assert hass.states.is_state(ACTION, "charge")
        assert hass.states.is_state(MODE, "auto")
        assert (await status(hass))["settings"]["charge_power"] == 6500
        async with asyncio.timeout(8):
            while writes().count((RAM, 5000)) < 2 or writes().count((HOLD, 0)) < 2:
                await asyncio.sleep(0.02)
        assert sorted(writes()) == sorted([(PERMANENT, 0)] + [(RAM, 5000), (HOLD, 0)] * 2)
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
        assert len(writes()) == 5
        await gx.control(dess=False)
        await eventually(lambda: len(writes()) >= 7)
        async with asyncio.timeout(5):
            while (await status(hass))["cleanup"]:
                await asyncio.sleep(0.05)
        cleaned = await status(hass)
        assert sorted(writes()[5:]) == sorted([(RAM, 0), (HOLD, -1)])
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
        assert len(writes()) == 7
        await hass.services.async_call("select", "select_option", auto, context=operator, blocking=True)
        assert hass.states.is_state(MODE, "auto")
        await eventually(lambda: len(writes()) >= 9)
        await eventually(lambda: sum(path.startswith("W/") for _, path in traffic(gx)) >= 9)
        assert sorted(writes()[7:]) == sorted([(RAM, 5000), (HOLD, 0)])
        assert [path for _, path in traffic(gx) if path.startswith("W/")] == [
            f"W/aabbccddeeff/{path}" for path, _ in writes()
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
        async with asyncio.timeout(8):
            while True:
                current = await status(hass)
                if (
                    current["observed"]["ram"] == watts
                    and current["commands"].get("ram", {}).get("state") == "confirmed"
                ):
                    return
                await asyncio.sleep(0.05)

    async def release():
        async with asyncio.timeout(10):
            while True:
                current = await status(hass)
                if current["connected"] and not current["cleanup"] and not current["blocker"]:
                    break
                await asyncio.sleep(0.05)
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
            async with asyncio.timeout(10):
                while not (await status(hass))["connected"]:
                    await asyncio.sleep(0.05)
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
