"""SOC protection through HA mode selection and ordered loopback GX traffic."""

import asyncio
import json
from contextlib import asynccontextmanager
from datetime import timedelta
from functools import partial
from shutil import which
from threading import Event
from time import monotonic

import pytest
from homeassistant.core import Context
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from victron_mqtt import Hub

from custom_components.victron_charge_control.const import DOMAIN, STORAGE_KEY_PREFIX
from custom_components.victron_charge_control.victron.client import GXClient
from dev.gx.lab import simulator
from dev.gx.tests.test_protocol import RAM, SOC, connection, drop, eventually, traffic, writer_id

from .test_gx_actions import OPTIMIZED, status
from .test_gx_flow import controller_hass as controller_hass, gx_entry
from .test_gx_history import patch_store as patch_store
from .test_gx_replay import ACTION, BINDING, record_gx, select_mode, start
from .test_gx_stop_rehearsal import PERMANENT, wait_for_status

MINIMUM = "settings/0/Settings/CGwacs/BatteryLife/MinimumSocLimit"
pytestmark = pytest.mark.skipif(
    not which("mosquitto") or not which("mosquitto_passwd"), reason="GX simulator requires Mosquitto",
)


def delayed_full_publish(monkeypatch, gx, first):
    """Age one observer receipt while the Hub is still connecting."""
    aging, received = Event(), Event()

    def clock():
        if aging.is_set():
            received.set()
            return monotonic() - 16
        return monotonic()

    monkeypatch.setattr(
        "custom_components.victron_charge_control.victron.runtime.GXClient", partial(GXClient, clock=clock),
    )
    connect = Hub.connect

    async def delayed_connect(hub):
        # The observer is already subscribed before the Hub asks for the full publish.
        async with connection(gx, "early-soc") as source:
            aging.set()
            source.publish(f"N/aabbccddeeff/{SOC}", json.dumps({"value": first}))
            await eventually(received.is_set)
            aging.clear()
        await connect(hub)

    return delayed_connect


@pytest.mark.parametrize(("delivery", "peak", "end", "hysteresis", "action", "watts"), [
    ("reconnect", [95], 94, 2, "idle", 0),
    ("reconnect", [95], 93, 2, "idle", 0),
    ("reconnect", [95], 92, 2, "charge", 3000),
    ("reconnect", [95, None], 94, 2, "idle", 0),
    ("reconnect", [95], 95, 0, "idle", 0),
    ("reconnect", [95], 94, 0, "charge", 3000),
    ("live", [95], 94, 2, "idle", 0),
    ("startup", [95], 94, 2, "idle", 0),
    ("restore", [95], 94, 2, "idle", 0),
    ("rejected", [95], 94, 2, "charge", 3000),
    ("aged", [95], 94, 2, "idle", 0),
])
async def test_max_soc_crossing_while_off(controller_hass, monkeypatch, delivery, peak, end, hysteresis, action, watts):
    hass = controller_hass
    reports = []
    crossing = [(SOC, value) for value in peak]
    async with (
        simulator(reports=OPTIMIZED, sync_reports=reports) as gx,
        record_gx(gx, ["W/#", f"N/+/{SOC}"], lambda op, path, value: (path, value)) as frames,
    ):
        if delivery == "startup":
            reports.extend(crossing)
            await gx.control(soc=end)
        if delivery == "aged":
            delayed = delayed_full_publish(monkeypatch, gx, 95)
        await start(hass, gx)
        [entry] = hass.config_entries.async_entries(DOMAIN)
        if delivery != "startup":
            assert (await status(hass))["measured"]["soc"] == 65
        if hysteresis == 0:
            await hass.services.async_call("number", "set_value", {
                "entity_id": "number.victron_charge_control_soc_hysteresis", "value": 0,
            }, blocking=True)

        if delivery == "aged":
            monkeypatch.setattr(Hub, "connect", delayed)
            await drop(gx, writer_id(gx))
            await wait_for_status(hass, lambda s: not s["connected"])
            await gx.control(soc=end)
        elif delivery in ("reconnect", "rejected"):
            first = writer_id(gx)
            await drop(gx, first)
            await wait_for_status(hass, lambda s: not s["connected"])
            reports.extend(crossing)
            if delivery == "rejected":
                # Wait until this unsupported generation closes before starting a healthy one.
                await gx.control(soc=end, firmware="v3.49")
                await eventually(lambda: (SOC, 95) in frames)
                [rejected] = {sender for sender, topic in traffic(gx) if topic.endswith("/keepalive")} - {first}
                await eventually(lambda: f"Client {rejected} disconnected." in gx.trace)
                reports.clear()
                await gx.control(firmware="v3.85")
            else:
                await gx.control(soc=end)
        elif delivery == "live":
            await gx.control(soc=95)
            await wait_for_status(hass, lambda s: s["measured"]["soc"] == 95)
            await gx.control(soc=end)
        elif delivery == "restore":
            assert await hass.config_entries.async_unload(entry.entry_id)
            reports.extend(crossing)
            await gx.control(soc=end)
            assert await hass.config_entries.async_setup(entry.entry_id)

        ready = await wait_for_status(hass, lambda s: s["measured"]["soc"] == end and not s["blocker"])
        assert ready["mode"] == "off" and not ready["latched"]
        expected = [*crossing, (SOC, end)]
        await eventually(lambda: any(frames[i:i + len(expected)] == expected for i in range(len(frames))))
        assert all(path == SOC for path, _ in frames)

        await select_mode(hass, "force_charge")
        await wait_for_status(hass, lambda s: s["commands"].get("ram", {}).get("state") == "confirmed")
        await eventually(lambda: any(path == RAM for path, _ in frames))
        assert [(path, value) for path, value in frames if path != SOC] == [(PERMANENT, 0), (RAM, watts)]
        assert hass.states.is_state(ACTION, action)
        assert await hass.config_entries.async_unload(entry.entry_id)


async def start_recovery(hass, gx):
    hass.states.async_set("sensor.epex_spot", "8", {"unit_of_measurement": "ct/kWh"})
    entry = gx_entry(gx, binding={**BINDING, "recovery": True}, epex_spot_entity="sensor.epex_spot")
    await hass.config_entries.async_add(entry)
    await select_mode(hass, "manual")
    return entry


async def test_reconnect_can_complete_recovery_at_an_intermediate_minimum(controller_hass):
    hass = controller_hass
    reports = []
    async with (
        simulator(reports={**OPTIMIZED, SOC: 18, MINIMUM: 20}, sync_reports=reports) as gx,
        record_gx(gx, ["W/#"], lambda op, path, value: (path, value)) as writes,
    ):
        entry = await start_recovery(hass, gx)
        await wait_for_status(hass, lambda s: s["observed"]["ram"] == 3000)
        assert hass.states.get(ACTION).attributes["soc_recovery_target"] == 21

        await drop(gx, writer_id(gx))
        await wait_for_status(hass, lambda s: s["latched"] and not s["connected"])
        # SOC 19 meets the 18 + 1 target before the GX restores its 20% minimum.
        reports.extend([(MINIMUM, 18), (SOC, 19), (MINIMUM, 20)])
        await gx.control(soc=19)
        ready = await wait_for_status(hass, lambda s: s["connected"] and not s["blocker"] and not s["cleanup"])
        assert ready["latched"] and ready["mode"] == "off"
        operator = Context(user_id=(await hass.auth.async_create_user("Operator")).id)
        await hass.services.async_call(
            DOMAIN, "release_gx_stop", {"stop_id": ready["stop_id"]}, context=operator, blocking=True,
        )
        await select_mode(hass, "manual")
        await wait_for_status(hass, lambda s: s["commands"].get("ram", {}).get("state") == "confirmed")
        await eventually(lambda: len(writes) >= 4)
        assert writes == [(PERMANENT, 0), (RAM, 3000), (RAM, 0), (RAM, 0)]
        assert hass.states.is_state(ACTION, "idle")
        assert hass.states.get(ACTION).attributes["soc_recovery_target"] is None
        assert await hass.config_entries.async_unload(entry.entry_id)


@asynccontextmanager
async def restoring_plan(hass, entry, monkeypatch):
    """Hold only the HA plan read until the selected GX sequence is complete."""
    loading, resume = asyncio.Event(), asyncio.Event()
    load = Store.async_load

    async def delayed_load(store):
        if store.key == f"{STORAGE_KEY_PREFIX}.{entry.entry_id}":
            loading.set()
            await resume.wait()
        return await load(store)

    monkeypatch.setattr(Store, "async_load", delayed_load)
    setup = asyncio.create_task(hass.config_entries.async_setup(entry.entry_id))
    try:
        await asyncio.wait_for(loading.wait(), 5)
        yield
    finally:
        resume.set()
        assert await setup


@pytest.mark.parametrize(("sequence", "end", "action", "watts", "target", "paused"), [
    # Only the obsolete SOC 19 would start recovery at the new 21% minimum.
    ([(MINIMUM, 21), (SOC, 20), (MINIMUM, 20)], 20, "idle", 0, None, False),
    ([(MINIMUM, 20), (SOC, 18)], 19, "charge", 3000, 21, False),
    ([(MINIMUM, 20), (SOC, 18), (MINIMUM, 18), (SOC, 19), (MINIMUM, 20)], 19, "idle", 0, None, False),
    ([(MINIMUM, 97), (SOC, 95)], 94, "idle", 0, 95, True),
    # Release inside the burst does not skip restart confirmation.
    ([(MINIMUM, 97), (SOC, 95), (SOC, 92)], 94, "idle", 0, 95, False),
], ids=["new-session", "start", "complete", "max-soc", "confirm-restart"])
async def test_recovery_reconnect_during_plan_restore(
    controller_hass, monkeypatch, sequence, end, action, watts, target, paused,
):
    hass = controller_hass
    reports = [(MINIMUM, 20)]
    async with simulator(reports={**OPTIMIZED, SOC: 19}, sync_reports=reports) as gx:
        entry = await start_recovery(hass, gx)
        await wait_for_status(hass, lambda s: s["observed"]["ram"] == 0)
        assert await hass.config_entries.async_unload(entry.entry_id)
        gx.trace.clear()

        async with record_gx(gx, ["W/#"], lambda op, path, value: (path, value)) as writes:
            async with restoring_plan(hass, entry, monkeypatch):
                await drop(gx, writer_id(gx))
                await wait_for_status(hass, lambda s: not s["connected"])
                reports[:] = sequence
                await gx.control(soc=end)
                await wait_for_status(hass, lambda s: s["measured"]["soc"] == end)
                assert writes == []

            await eventually(lambda: bool(writes))
            assert writes == [(RAM, watts)]
            assert (await status(hass))["mode"] == "manual"
            desired = hass.states.get(ACTION)
            assert desired.state == action
            assert desired.attributes["soc_recovery_target"] == target
            assert desired.attributes["soc_recovery_paused_by_max_soc"] is paused
            assert await hass.config_entries.async_unload(entry.entry_id)


async def test_restore_cannot_start_recovery_from_soc_expired_before_the_minimum(controller_hass, monkeypatch):
    hass = controller_hass
    reports = [(MINIMUM, 20)]
    async with simulator(reports={**OPTIMIZED, SOC: 19}, sync_reports=reports) as gx:
        entry = await start_recovery(hass, gx)
        await wait_for_status(hass, lambda s: s["observed"]["ram"] == 0)
        assert await hass.config_entries.async_unload(entry.entry_id)
        monkeypatch.setattr(Hub, "connect", delayed_full_publish(monkeypatch, gx, 18))
        async with record_gx(gx, ["W/#"], lambda op, path, value: (path, value)) as writes:
            assert await hass.config_entries.async_setup(entry.entry_id)
            await eventually(lambda: bool(writes))
            assert writes == [(RAM, 0)]
            assert (await status(hass))["mode"] == "manual"
            assert hass.states.get(ACTION).attributes["soc_recovery_target"] is None
            assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("gap", ["reconnect", "expired"])
async def test_restored_force_charge_must_confirm_after_a_gap(controller_hass, monkeypatch, gap):
    hass = controller_hass
    now = dt_util.now()
    monkeypatch.setattr(dt_util, "now", lambda time_zone=None: now)
    async with simulator(reports=OPTIMIZED) as gx:
        await start(hass, gx)
        [entry] = hass.config_entries.async_entries(DOMAIN)
        await select_mode(hass, "force_charge")
        await wait_for_status(hass, lambda s: s["observed"]["ram"] == 3000)
        assert await hass.config_entries.async_unload(entry.entry_id)
        gx.trace.clear()
        if gap == "expired":
            # The HA confirmation clock advances 31s while the MQTT receipt clock
            # crosses the 15s freshness boundary with both channels still up.
            delay = 16
            monkeypatch.setattr(
                "custom_components.victron_charge_control.victron.runtime.GXClient",
                partial(GXClient, clock=lambda: monotonic() - delay),
            )

        async with record_gx(gx, ["W/#"], lambda op, path, value: (path, value)) as writes:
            async with restoring_plan(hass, entry, monkeypatch):
                for soc in (95, 92):
                    await gx.control(soc=soc)
                    await wait_for_status(hass, lambda s: s["measured"]["soc"] == soc)
                if gap == "reconnect":
                    await drop(gx, writer_id(gx))
                    await wait_for_status(hass, lambda s: not s["connected"])
                else:
                    delay = 0
                    stale = await status(hass)
                    assert stale["connected"] and stale["capabilities"]["soc"] == "stale"
                now += timedelta(seconds=31)
                await gx.control(soc=94, restart=gap == "expired")
                await wait_for_status(hass, lambda s: s["measured"]["soc"] == 94)
                assert writes == []

            await eventually(lambda: bool(writes))
            assert writes == [(RAM, 0)]
            assert (await status(hass))["mode"] == "force_charge"
            assert hass.states.is_state(ACTION, "idle")
            now += timedelta(seconds=30)
            await gx.control(soc=94)
            await eventually(lambda: (RAM, 3000) in writes)
            assert hass.states.is_state(ACTION, "charge")
            assert await hass.config_entries.async_unload(entry.entry_id)
