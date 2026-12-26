"""Recent diagnostic history through HA services and the administrator card."""

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
import json
import logging
import shutil
from threading import Event

from aiohttp import ClientSession
import pytest
import voluptuous as vol
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import Context
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util

from dev.gx.tests.test_protocol import RAM, traffic

from .test_gx_actions import OPTIMIZED, bound_entry, set_mode
from .test_gx_flow import controller_hass as controller_hass, gx as gx
from .test_gx_replay import start
from .test_gx_stop_rehearsal import wait_for_status
from .test_recording import action, recording_rows, websocket


MARKERS = "/api/victron_charge_control/markers"


async def auth_headers(hass, user):
    refresh = await hass.auth.async_create_refresh_token(user, client_id="https://example.test")
    return {"Authorization": f"Bearer {hass.auth.async_create_access_token(refresh)}"}


@pytest.fixture
async def marker_api(controller_hass):
    async with admin_client(controller_hass) as client:
        yield client


@asynccontextmanager
async def admin_client(hass):
    owner = await hass.auth.async_create_user("Operator")
    await hass.http.start()
    try:
        async with ClientSession(
            base_url=f"http://127.0.0.1:{hass.http.server_port}", headers=await auth_headers(hass, owner)
        ) as client:
            yield client
    finally:
        await hass.http.stop()


async def test_card_notes_stay_out_of_logs_and_websocket_frames(controller_hass, gx, marker_api, caplog):
    hass = controller_hass
    note = "private event description"
    viewer = await hass.auth.async_create_user("Viewer")
    denied = await auth_headers(hass, viewer)
    async with bound_entry(hass, gx):
        caplog.set_level(logging.DEBUG)
        async with marker_api.post(MARKERS, json={"comment": note}) as response:
            assert response.status == 400 and (await response.json())["code"] == "marker_inactive"
        await action(hass, "start_recording")
        for value in (note * 30, {"nested": note}):
            async with marker_api.post(MARKERS, json={"comment": value}) as response:
                assert response.status == 400 and note not in await response.text()
        async with marker_api.post(MARKERS, json={"comment": note}, headers=denied) as response:
            assert response.status == 403
        async with marker_api.post(MARKERS, json={"comment": note}) as response:
            assert response.status == 200 and note not in await response.text()
        saved = await action(hass, "stop_recording")
        session_id = saved["session_id"]
        rows = await recording_rows(hass, session_id)
        [marker] = [row for row in rows if row["kind"] == "marker"]
        assert marker["has_note"] and note not in repr(rows)
        params = {"session_id": session_id, "offset": marker["sequence"], "limit": 1}
        async with marker_api.get(MARKERS, params=params, headers=denied) as response:
            assert response.status == 403
        async with marker_api.get(MARKERS, params=params) as response:
            assert response.headers["Cache-Control"] == "no-store"
            assert await response.json() == {str(marker["sequence"]): note}
        async with marker_api.get(MARKERS, params=params | {"limit": 101}) as response:
            assert response.status == 400
        async with marker_api.get(MARKERS, params=params | {"session_id": "0" * 32}) as response:
            assert response.status == 404
        assert note not in caplog.text
    async with marker_api.get(MARKERS, params=params) as response:
        assert response.status == 404


async def page_notes(client, session_id, offset):
    async with client.get(MARKERS, params={"session_id": session_id, "offset": offset, "limit": 100}) as response:
        assert response.status == 200
        return await response.json()


async def rows_with_notes(hass, client, session_id):
    rows = await recording_rows(hass, session_id)
    for offset in range(0, len(rows), 100):
        for sequence, note in (await page_notes(client, session_id, offset)).items():
            rows[int(sequence)]["private_note"] = note
    return rows


async def test_markers_are_ordered_and_notes_are_private(controller_hass, gx, marker_api, monkeypatch, caplog):
    hass = controller_hass
    note = "<private> unplugged"
    async with bound_entry(hass, gx):
        events = []
        hass.bus.async_listen(EVENT_CALL_SERVICE, lambda event: events.append(event.data))
        with pytest.raises(ServiceValidationError, match="No active"):
            await action(hass, "mark_event", comment=note)
        await action(hass, "start_recording")
        instant = dt_util.utcnow()
        monkeypatch.setattr(dt_util, "utcnow", lambda: instant)
        marked = await action(hass, "mark_event", context=Context(parent_id="automation"), comment=note)
        card = await websocket(hass, action="mark")
        assert card["success"]
        saved = await action(hass, "stop_recording")
        rows = await rows_with_notes(hass, marker_api, saved["session_id"])
        first, second = [row for row in rows if row["kind"] == "marker"]
        assert first["sequence"] < second["sequence"]
        assert first["timestamp"] == second["timestamp"] == instant.isoformat(timespec="microseconds")
        assert first["private_note"] == note and "private_note" not in second
        assert note not in json.dumps([marked, card, saved, first["data"], await websocket(hass)])
        assert note not in repr(events) + caplog.text + repr(hass.states.async_all())


async def test_ring_opt_in_save_and_restart(controller_hass, gx, marker_api):
    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        initial = await action(hass, "recording_status")
        assert not initial["ring_enabled"] and initial["ring_minutes"] == 15
        assert initial["ring_coverage_seconds"] == initial["ring_bytes"] == 0
        with pytest.raises(ServiceValidationError, match="empty"):
            await action(hass, "save_ring_buffer")
        assert (await websocket(hass, action="configure", ring_enabled=True, ring_minutes=5))["success"]
        note = "Before reload"
        await action(hass, "mark_event", comment=note)
        status = await action(hass, "recording_status")
        assert not status["active"] and status["recording_count"] == 0
        assert 0 < status["ring_coverage_seconds"] < 5
        saved = await action(hass, "save_ring_buffer", context=Context(parent_id="automation"))
        assert saved["reason"] == "ring" and saved["truncated"] and saved["lookback_minutes"] == 5
        assert saved["started_at"] <= saved["ended_at"] and note not in json.dumps(saved)
        rows = await rows_with_notes(hass, marker_api, saved["session_id"])
        assert rows[0]["kind"] == "baseline" and rows[0]["elapsed_seconds"] == 0
        assert {row["kind"] for row in rows} >= {"settings", "safety"}
        assert [row["private_note"] for row in rows if row["kind"] == "marker"] == [note]
        assert await hass.config_entries.async_reload(entry.entry_id)
        status = await action(hass, "recording_status")
        assert status["ring_enabled"] and status["ring_minutes"] == 5
        snapshot = (await websocket(hass, action="save", lookback_minutes=1))["result"]["recordings"][0]
        assert snapshot["lookback_minutes"] == 1 and snapshot["truncated"]
        assert not any(row["kind"] == "marker" for row in await rows_with_notes(hass, marker_api, snapshot["session_id"]))
        status = (await websocket(hass, action="configure", ring_enabled=False))["result"]["status"]
        assert status["ring_bytes"] == 0
        with pytest.raises(ServiceValidationError, match="empty"):
            await action(hass, "save_ring_buffer")


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_time_eviction_and_lookback_preserve_context(controller_hass, gx, marker_api, monkeypatch):
    hass = controller_hass
    await start(hass, gx)
    assert (await websocket(hass, action="configure", ring_enabled=True))["success"]
    assert (await websocket(hass, action="configure", ring_minutes=5))["success"]
    await action(hass, "mark_event", comment="expired")
    await set_mode(hass, "force_charge")
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == 3000)
    await set_mode(hass, "off")
    await wait_for_status(hass, lambda s: not s["cleanup"])
    now, utc = hass.loop.time, dt_util.utcnow
    jump = 270
    monkeypatch.setattr(hass.loop, "time", lambda: now() + jump)
    monkeypatch.setattr(dt_util, "utcnow", lambda: utc() + timedelta(seconds=jump))
    await action(hass, "mark_event", comment="older")
    await asyncio.sleep(.02)
    jump = 350
    await asyncio.sleep(.02)
    await action(hass, "mark_event", comment="newest")
    status = await action(hass, "recording_status")
    assert status["ring_coverage_seconds"] == pytest.approx(300)
    for minutes, expected in ((1, ["newest"]), (5, ["older", "newest"])):
        saved = await action(hass, "save_ring_buffer", lookback_minutes=minutes)
        assert not saved["truncated"] and saved["duration_seconds"] == pytest.approx(minutes * 60)
        interval = datetime.fromisoformat(saved["ended_at"]) - datetime.fromisoformat(saved["started_at"])
        assert interval == timedelta(minutes=minutes)
        assert saved["samples"] and saved["dropped_samples"] > 0
        rows = await rows_with_notes(hass, marker_api, saved["session_id"])
        assert [row["private_note"] for row in rows if row["kind"] == "marker"] == expected
        assert rows[0]["kind"] == "baseline" and rows[0]["data"]["mode"]["value"] == "off"
        assert rows[0]["timestamp"] == saved["started_at"]
        assert [r["sequence"] for r in rows] == list(range(len(rows)))
        assert all(0 <= r["elapsed_seconds"] <= 60 * minutes for r in rows)
        prior = [r for r in rows if r.get("context")]
        assert any(r["kind"] == "safety" for r in prior)
        assert any(r["kind"] == "command" and r["data"]["role"] == "ram" for r in prior)
        decision = next(r for r in prior if r["kind"] == "decision")
        assert any(r["kind"] == "settings" and r["data"]["revision"] == decision["data"]["revision"] for r in prior)
        page = (await websocket(hass, "recording_details", session_id=saved["session_id"], limit=1))["result"]
        assert page["preceding_decision"] == decision
        assert page["revisions"][decision["data"]["revision"]]["values"]["control_mode"] == "off"


async def test_memory_limit_shortens_coverage_without_losing_baseline(controller_hass, gx, marker_api):
    hass = controller_hass
    async with bound_entry(hass, gx):
        assert (await websocket(hass, action="configure", ring_enabled=True, ring_minutes=60))["success"]
        await action(hass, "mark_event", comment="oldest")
        before = await action(hass, "recording_status")
        for _ in range(16_000):
            await action(hass, "mark_event", comment="🔋" * 500)
        await action(hass, "mark_event", comment="newest")
        status = await action(hass, "recording_status")
        assert 30_000_000 < status["ring_bytes"] <= 32_000_000
        assert status["ring_memory_limited"] and not before["ring_memory_limited"]
        assert status["recording_count"] == 0
        saved = await action(hass, "save_ring_buffer")
        assert saved["truncated"] and saved["started_at"] > before["ring_started_at"]
        first = (await websocket(hass, "recording_details", session_id=saved["session_id"], limit=10))["result"]["rows"]
        assert first[0]["kind"] == "baseline" and first[0]["data"]["mode"]["value"] == "off"
        assert {row["kind"] for row in first} >= {"settings", "safety", "marker"}
        assert "oldest" not in repr(first)
        notes = await page_notes(marker_api, saved["session_id"], saved["total_rows"] - 10)
        assert "newest" in notes.values()


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
@pytest.mark.parametrize("ring_first", [False, True])
async def test_overlapping_capture_keeps_one_stream(controller_hass, gx, marker_api, ring_first):
    hass = controller_hass
    await start(hass, gx)

    async def enable_ring():
        assert (await websocket(hass, action="configure", ring_enabled=True))["success"]

    if ring_first:
        await enable_ring()
    else:
        await action(hass, "start_recording")
    await set_mode(hass, "force_charge")
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == 3000)
    if ring_first:
        await action(hass, "start_recording")
    else:
        await enable_ring()
    await action(hass, "mark_event", comment="both")
    await set_mode(hass, "off")
    await wait_for_status(hass, lambda s: not s["cleanup"])
    await asyncio.sleep(.05)
    def requests():
        return [topic for _, topic in traffic(gx) if topic.startswith(("R/", "W/"))]

    before = requests()
    subscriptions = sum(line.startswith("Received SUBSCRIBE") for line in gx.trace)
    saved = await action(hass, "save_ring_buffer")
    assert (await action(hass, "recording_status"))["active"]
    if ring_first:
        assert (await websocket(hass, action="configure", ring_enabled=False))["success"]
        await action(hass, "mark_event", comment="manual only")
    timed = await action(hass, "stop_recording")
    assert timed["recording_count"] == 2 and timed["session_id"] != saved["session_id"]
    assert before == requests() and subscriptions == sum(line.startswith("Received SUBSCRIBE") for line in gx.trace)
    assert [topic for topic in before if topic.endswith(RAM) and topic.startswith("W/")] == [
        f"W/aabbccddeeff/{RAM}", f"W/aabbccddeeff/{RAM}",
    ]
    snapshots = [await rows_with_notes(hass, marker_api, summary["session_id"]) for summary in [saved, timed]]
    for rows in snapshots:
        assert [r["private_note"] for r in rows if r["kind"] == "marker"].count("both") == 1
        assert {r["kind"] for r in rows} >= {"settings", "safety", "command", "decision"}
        assert len([r for r in rows if r["kind"] == "command" and r["data"]["role"] == "ram"
                    and r["data"]["transition"] == "sent" and r["data"]["cleanup"]]) == 1
    ring_marker, timed_marker = [r for rows in snapshots for r in rows if r.get("private_note") == "both"]
    assert ring_marker["timestamp"] == timed_marker["timestamp"]
    new_destination = snapshots[int(ring_first)]
    context = [r for r in new_destination if r.get("context")]
    assert {r["kind"] for r in context} >= {"settings", "safety", "command", "decision"}
    session = timed if ring_first else saved
    chart = (await websocket(hass, "recording_chart", session_id=session["session_id"]))["result"]
    assert chart["series"]["dispatch"][0] == [chart["start"], "charge"]
    if ring_first:
        assert "manual only" not in repr(snapshots[0]) and "manual only" in repr(snapshots[1])


async def test_history_fields_cannot_be_persisted_as_settings(controller_hass, gx):
    hass = controller_hass
    async with bound_entry(hass, gx):
        for value in (0, 61, True, 1.5, "1"):
            with pytest.raises(vol.Invalid):
                await action(hass, "save_ring_buffer", lookback_minutes=value)
            assert not (await websocket(hass, action="save", lookback_minutes=value))["success"]
        for value in ("a" * 501, {"nested": "note"}):
            with pytest.raises(vol.Invalid):
                await action(hass, "mark_event", comment=value)
        assert not (await websocket(hass, action="mark", comment="unused"))["success"]
        for fields in ({"ring_minutes": 10}, {"ring_minutes": 5.0}, {"ring_enabled": 1},
                       {"comment": "must stay private"}, {"lookback_minutes": 1}):
            assert not (await websocket(hass, action="configure", **fields))["success"]
        assert "must stay private" not in repr(await websocket(hass))


async def test_mark_during_slow_save_uses_action_time_and_next_window(controller_hass, gx, marker_api, monkeypatch):
    hass = controller_hass
    async with bound_entry(hass, gx):
        assert (await websocket(hass, action="configure", ring_enabled=True))["success"]
        started, resume = Event(), Event()
        disk_usage = shutil.disk_usage

        def slow_disk(path):
            started.set()
            resume.wait(5)
            return disk_usage(path)

        with monkeypatch.context() as patch:
            patch.setattr(shutil, "disk_usage", slow_disk)
            in_progress = asyncio.create_task(action(hass, "save_ring_buffer"))
            try:
                assert await asyncio.to_thread(started.wait, 2)
                await asyncio.wait_for(action(hass, "mark_event", comment="during save"), .5)
            finally:
                resume.set()
                before = await in_progress
        after = await action(hass, "save_ring_buffer")
        assert "during save" not in repr(await rows_with_notes(hass, marker_api, before["session_id"]))
        assert "during save" in repr(await rows_with_notes(hass, marker_api, after["session_id"]))
