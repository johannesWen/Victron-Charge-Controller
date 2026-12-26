"""Opt-in accelerated HA recording rehearsal. See docs/reference/diagnostics-load.md."""

import asyncio
from contextlib import contextmanager
from datetime import timedelta
import json
from resource import RUSAGE_SELF, getrusage
from tempfile import TemporaryFile
from threading import Event, Thread
from time import monotonic
from zipfile import ZipFile

from aiohttp import ClientSession
import pytest
from homeassistant.util import dt as dt_util

from custom_components.victron_charge_control.const import DOMAIN
from dev.gx.tests.test_protocol import RAM
from .test_gx_actions import OPTIMIZED, set_mode
from .test_gx_flow import controller_hass as controller_hass, gx as gx
from .test_gx_stop_rehearsal import trace as trace, wait_for_status
from .test_measurements import setup
from .test_recording import action, websocket
from .test_recent_history import auth_headers
from .test_recording_export import EXPORT

DAY = 86400
METER = "sensor.local_power"
WATTS = {"unit_of_measurement": "W"}


def latency(times):
    times = sorted(times)
    return {"count": len(times), "p95_ms": times[int(.95 * len(times))], "max_ms": times[-1]}


@contextmanager
def heartbeat(results):
    """Use wall time independent of the accelerated HA scheduler."""
    loop = asyncio.get_running_loop()
    stop = Event()
    times = []
    start = monotonic()

    def sample(deadline):
        times.append(1000 * (monotonic() - deadline))

    def pulse():
        while True:
            deadline = monotonic() + .005
            if stop.wait(.005):
                return
            loop.call_soon_threadsafe(sample, deadline)

    thread = Thread(target=pulse)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()
    results.update(wall_seconds=monotonic() - start, loop=latency(times),
                   peak_rss_kib=getrusage(RUSAGE_SELF).ru_maxrss)
    print(json.dumps(results), flush=True)


async def inspect_day(hass, status, results):
    session = {"session_id": status["session_id"]}
    start = monotonic()
    chart = await websocket(hass, "recording_chart", response_timeout=300, **session)
    results["chart_seconds"] = monotonic() - start
    assert chart["success"]
    power = chart["result"]["series"]["grid_power"]
    assert len(power) <= 1024 and any(value is None for _, value in power)
    owner = await hass.auth.async_create_user("Operator")
    await hass.http.start()
    try:
        async with ClientSession(
            base_url=f"http://127.0.0.1:{hass.http.server_port}", headers=await auth_headers(hass, owner)
        ) as client:
            start = monotonic()
            async with client.post(EXPORT, json={"action": "download", **session}) as response:
                assert response.status == 200
                with TemporaryFile() as output:
                    async for chunk in response.content.iter_chunked(262144):
                        await asyncio.to_thread(output.write, chunk)
                    results["support_zip_bytes"] = output.tell()
                    results["export_seconds"] = monotonic() - start
                    with ZipFile(output) as archive:
                        meta = json.loads(archive.read("metadata.json"))
                        results["counts"] = meta["counts"]
                        assert meta["variant"] == "support"
                        assert meta["counts"]["sample"] == status["samples"]
                        for field in ("dropped_samples", "dropped_events", "expected_samples"):
                            assert meta["coverage"][field] == status[field]
    finally:
        await hass.http.stop()


async def probe(hass, trace):
    """Time the HA request through receipt of the actual RAM write."""
    start = monotonic()
    await set_mode(hass, "force_charge")
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == 3000)
    await set_mode(hass, "off")
    await wait_for_status(hass, lambda s: not s["cleanup"])
    sent = next(t for op, key, value, t in trace if op == "W" and key == RAM and value == 3000 and t >= start)
    return 1000 * (sent - start)


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
@pytest.mark.parametrize("enabled", [False, True], ids=["disabled", "recording"])
async def test_day(controller_hass, gx, monkeypatch, enabled, trace):
    hass = controller_hass
    hass.states.async_set(METER, "0", WATTS)
    await setup(hass, gx, "external", grid_power_entity=METER)
    if enabled:
        assert (await websocket(hass, action="configure", ring_enabled=True))["success"]
        started = await action(hass, "start_recording", duration_minutes=DAY // 60)
        assert started["profile"] == "high_detail" and started["storage_limit_mb"] == 500

    results = {"enabled": enabled}
    with heartbeat(results):
        status = await simulate(hass, gx, monkeypatch, trace, results)
    if enabled:
        assert status["reason"] == "completed" and status["expected_samples"] == DAY
        assert status["samples"] + status["dropped_samples"] == DAY
        assert not status["unknown_loss"] and not status["last_error"]
        assert status["storage_bytes"] <= 500_000_000
        investigation = {}
        with heartbeat(investigation):
            await inspect_day(hass, status, investigation)
        assert investigation["support_zip_bytes"] > 0
    else:
        assert not status["recording_count"] and not status["ring_active"]


async def simulate(hass, gx, monkeypatch, trace, results):
    clock, utc, jump = hass.loop.time, dt_util.utcnow, 0
    monkeypatch.setattr(hass.loop, "time", lambda: clock() + jump)
    monkeypatch.setattr(dt_util, "utcnow", lambda: utc() + timedelta(seconds=jump))
    commands = []
    ring_bytes, coverage = [], []
    stress_losses = {"dropped_samples": 0, "dropped_events": 0}
    zero = clock()
    for second in range(1, DAY + 1):
        jump = max(jump, zero + second - clock())
        hour, offset = divmod(second, 3600)
        if offset == 30:
            await hass.services.async_call(DOMAIN, "set_fixed_plan_hour", {
                "plan": 1, "hour": hour, "action": "charge" if hour % 2 else "discharge",
            }, blocking=True)
            await gx.control(soc=50 + hour, battery=100 * hour, grid=500 - hour * 50)
        if second % 5 == 0:
            burst = 16 if second % 60 == 0 else 1
            if second % 21600 == 300:
                burst = 180
            for index in range(burst):
                reading = "unavailable" if 500 <= offset < 560 else str((second + index) % 3200 - 1600)
                hass.states.async_set(METER, reading, WATTS, timestamp=dt_util.utcnow().timestamp())
        if offset == 300:
            commands.append(await probe(hass, trace))
        if second % 21600 in (600, 660):
            lost = offset == 600
            await gx.control(lost_soc=lost)
            await wait_for_status(hass, lambda s: ("soc" in s["required_unavailable"]) == lost)
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        if second % 10 == 0:
            await hass.async_block_till_done()
        if second % 21600 in (290, 310):
            state = await action(hass, "recording_status")
            for key in stress_losses:
                stress_losses[key] += state[key] * (-1 if offset == 290 else 1)
        if second % 60 == 0:
            status = await action(hass, "recording_status")
            ring_bytes.append(status["ring_bytes"])
            assert ring_bytes[-1] <= 32_000_000
            if second >= 7200:
                coverage.append(status["ring_coverage_seconds"])
            if second == 3600 and results["enabled"]:
                assert status["ring_coverage_seconds"] == 900
                results["default_ring_bytes"] = ring_bytes[-1]
                assert (await websocket(hass, action="configure", ring_minutes=60))["success"]
        if second % 21600 == 0:
            print(f"{second // 3600} h, {status['samples']} samples, {status['storage_bytes']} B", flush=True)
    assert len(commands) == 24
    results.update(command=latency(commands), stress_losses=stress_losses, ring_bytes=max(ring_bytes),
                   coverage_seconds=[min(coverage), max(coverage)])
    for key in ("samples", "dropped_samples", "dropped_events", "size_bytes", "storage_bytes"):
        results[key] = status[key]
    return status
