"""Diagnostic isolation at the Home Assistant and simulated GX boundaries."""

import asyncio
from collections import Counter
from contextlib import asynccontextmanager, nullcontext
import shutil
from threading import Event
from time import monotonic
from unittest.mock import patch

import pytest

from custom_components.victron_charge_control.const import DOMAIN
from dev.gx.lab import simulator
from dev.gx.tests.test_protocol import RAM, traffic

from .test_gx_actions import OPTIMIZED, set_mode
from .test_gx_flow import controller_instance
from .test_gx_replay import ACTION, HOLD, record_gx, start, switch
from .test_gx_stop_rehearsal import PERMANENT, wait_for_status
from .test_incidents import configure
from .test_recent_history import admin_client
from .test_recording import action
from .test_recording_export import download


SCENARIOS = {
    "disabled": {},
    "buffering": {"ring": True},
    "recording": {"recording": True},
    "exporting": {"exporting": True},
    "pressure": {"recording": True, "pressure": True},
}


@asynccontextmanager
async def diagnostics(hass, client, *, ring=False, recording=False, exporting=False, pressure=False):
    if ring:
        await configure(hass, ring_enabled=True)
    if recording or exporting:
        await action(hass, "start_recording")
    if exporting:
        session = await action(hass, "stop_recording")

    # Hold a real export or a busy writer at the filesystem boundary.
    stalled, resume = Event(), Event()
    disk_usage = shutil.disk_usage

    def slow_disk(path):
        if str(path).endswith(f".{DOMAIN}"):
            stalled.set()
            assert resume.wait(20)
        return disk_usage(path)

    slow = exporting or pressure
    with patch("shutil.disk_usage", slow_disk) if slow else nullcontext():
        export = asyncio.create_task(download(client, session)) if exporting else None
        try:
            # Equal HA reports in short bursts let the healthy writer drain.
            for _ in range(4):
                for _ in range(75):
                    hass.states.async_set("sensor.surplus", "0", {"unit_of_measurement": "W"})
                await asyncio.sleep(.1)
            if slow:
                assert await asyncio.to_thread(stalled.wait, 2)
            yield
            status = await action(hass, "recording_status")
            assert status["active"] == recording
            assert status["ring_enabled"] == ring
            if pressure:
                assert status["dropped_events"] > 0
                print(f"Writer pressure dropped {status['dropped_events']} events")
            elif recording:
                assert status["samples"] > 0 and status["dropped_events"] == 0
            elif ring:
                assert status["ring_coverage_seconds"] > 0
        finally:
            resume.set()
            if export:
                assert "metadata.json" in await export
    if status["active"]:
        await action(hass, "stop_recording")


async def exercise(hass, gx, trace):
    await hass.services.async_call("number", "set_value", {
        "entity_id": "number.victron_charge_control_charge_power", "value": 6500,
    }, blocking=True)
    await switch(hass, "disable_discharge", True)
    await switch(hass, "measured_grid_import_limit", True)
    await set_mode(hass, "force_charge")
    charging = await wait_for_status(hass, lambda s: s["observed"]["ram"] == 5000 and s["observed"]["hold"] == 0)
    assert charging["settings"]["charge_power"] == 6500
    assert charging["settings"]["max_grid_setpoint"] == 5000
    assert all(charging["commands"][role]["state"] == "confirmed" for role in ("permanent", "ram", "hold"))
    assert hass.states.is_state(ACTION, "charge")

    lost = monotonic()
    await gx.control(phase_loss=True)
    paused = await wait_for_status(hass, lambda s: s["observed"]["ram"] == 0)
    assert paused["measured"]["grid_power"] is None
    assert paused["observed"]["hold"] == 0
    assert hass.states.is_state(ACTION, "idle")

    await gx.control(phase_loss=False, write_mode="reject")
    failed = await wait_for_status(hass, lambda s: s["commands"]["ram"]["state"] == "mismatch")
    assert hass.states.is_state(ACTION, "charge")
    await wait_for_status(hass, lambda s: s["commands"]["ram"]["state"] == "sent"
                          and s["commands"]["ram"]["observation"])
    await gx.control(write_mode="normal")
    stopped = await wait_for_status(hass, lambda s: s["latched"] and not s["cleanup"])
    assert stopped["mode"] == "off" and stopped["previous_mode"] == "force_charge"
    assert stopped["reason"] == "Two consecutive RAM verification failures"
    for command in (failed["commands"]["ram"], stopped["last_watchdog"]["command"]):
        assert command["state"] == "mismatch" and command["reads"] == 2
        assert command["value"] == 5000 and command["observation"]["value"] == 0
    for role, value in (("ram", 0), ("hold", -1)):
        assert stopped["commands"][role]["state"] == "confirmed"
        assert stopped["observed"][role] == value

    writes = [(path, value) for op, path, value, _ in trace if op == "W"]
    assert writes == [
        (PERMANENT, 0), (HOLD, 0), (RAM, 5000), (RAM, 0), (RAM, 5000),
        (HOLD, 0), (RAM, 5000), (HOLD, -1), (RAM, 0),
    ]
    idle, hold, first, pause, attempt, held, retry, release, clean = [
        stamp for op, _, _, stamp in trace if op == "W"
    ]
    match = next(t for op, path, value, t in trace if (op, path, value) == ("N", PERMANENT, 0))
    assert idle < match < first
    assert 0 < pause - lost < 1
    assert 4.5 < held - hold < 6
    assert 4.5 < retry - attempt < 6
    assert 1.8 < release - retry < 2.5
    assert 0 <= clean - release < .5
    return pause - lost, held - hold, retry - attempt, release - retry


async def test_control_traffic(tmp_path, unused_tcp_port_factory):
    """Compare every read, subscription and command in five fresh installations."""
    if not shutil.which("mosquitto") or not shutil.which("mosquitto_passwd"):
        pytest.skip("GX simulator requires Mosquitto")
    for mode, options in SCENARIOS.items():
        root = tmp_path / mode
        root.mkdir()
        async with (
            simulator(reports=OPTIMIZED) as gx,
            controller_instance(root, unused_tcp_port_factory()) as hass,
            admin_client(hass) as client,
            record_gx(gx, ["W/#", f"N/aabbccddeeff/{PERMANENT}"],
                      lambda op, path, value: (op, path, value, monotonic())) as trace,
        ):
            hass.states.async_set("sensor.surplus", "0", {"unit_of_measurement": "W"})
            await start(hass, gx, solar_surplus_entity="sensor.surplus")
            async with diagnostics(hass, client, **options):
                pause, hold, retry, watchdog = await exercise(hass, gx, trace)
            # Ignore random client IDs and the interleaving of independent polls.
            reads = Counter(path for _, path in traffic(gx) if path.startswith("R/"))
            writes = [path for _, path in traffic(gx) if path.startswith("W/")]
            filters = Counter(line for line in gx.trace if "(QoS " in line)
            print(
                f"{mode}  R={reads.total()} W={len(writes)} filters={filters.total()} "
                f"pause={pause:.4f}s hold={hold:.4f}s retry={retry:.4f}s watchdog={watchdog:.4f}s"
            )
            if mode == "disabled":
                assert reads[f"R/aabbccddeeff/{RAM}"] == 5
                assert filters["N/aabbccddeeff/# (QoS 0)"] == 1
                baseline = reads, writes, filters
            else:
                assert (reads, writes, filters) == baseline, mode
