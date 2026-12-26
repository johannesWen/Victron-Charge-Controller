"""Authenticated local recording exports from Home Assistant and the simulated GX."""

import asyncio
import csv
from io import BytesIO, StringIO
import json
from zipfile import ZipFile

import pytest

from .test_gx_actions import OPTIMIZED, notifications as notifications, set_mode
from .test_gx_stop_rehearsal import wait_for_status
from .test_measurements import setup
from .test_recording import action, recording_rows, websocket
from .test_gx_flow import controller_hass as controller_hass, gx as gx
from .test_recent_history import auth_headers, marker_api as marker_api

EXPORT = "/api/victron_charge_control/export"


async def test_every_request_requires_an_active_administrator(controller_hass, gx, marker_api):
    hass = controller_hass
    await setup(hass, gx)
    await action(hass, "start_recording")
    await action(hass, "mark_event", comment="private_marker")
    session = await action(hass, "stop_recording")
    rows = await recording_rows(hass, session["session_id"])
    [stamp] = [row["timestamp"] for row in rows if row["kind"] == "marker"]
    bounds = {"start": stamp, "end": stamp, "include_notes": True}
    assert b"private_marker" in (await download(marker_api, session, **bounds))["events.jsonl"]
    owner = next(user for user in await hass.auth.async_get_users() if user.is_owner)
    viewer = await hass.auth.async_create_user("Viewer")
    for user in (viewer, owner):
        headers = await auth_headers(hass, user)
        if user.is_owner:
            user.is_active = False
        for operation in ("preview", "report", "download", "original"):
            request = {"session_id": session["session_id"], "action": operation}
            if operation != "original":
                request.update(bounds)
            async with marker_api.post(EXPORT, json=request, headers=headers) as response:
                assert response.status in (401, 403)


async def download(client, session, **options):
    data = {"action": "download", "session_id": session["session_id"], **options}
    async with client.post(EXPORT, json=data) as response:
        assert response.status == 200 and response.headers["Cache-Control"] == "no-store"
        assert response.content_type == "application/zip"
        name = options.get("variant", "support") if data["action"] != "original" else "personal-original"
        assert response.content_disposition.filename == f"victron-{name}.zip"
        with ZipFile(BytesIO(await response.read())) as archive:
            return {name: archive.read(name) for name in archive.namelist()}


@pytest.mark.parametrize("gx", [{"reports": {**OPTIMIZED, "platform/0/ProductName": "Cerbo GX"}}], indirect=True)
async def test_support_zip_preserves_evidence_and_excludes_private_data(controller_hass, gx, marker_api):
    from custom_components.victron_charge_control.diagnostics import async_get_config_entry_diagnostics

    hass = controller_hass
    entry = await setup(hass, gx, https_pin="private_pin", import_price_formula="price + 2 # private_comment")
    await hass.services.async_call("victron_charge_control", "set_fixed_plan_name", {
        "plan": 1, "name": "private_name",
    }, blocking=True)
    await action(hass, "start_recording")
    await action(hass, "mark_event", comment="private_marker")
    standard = await async_get_config_entry_diagnostics(hass, entry)
    assert standard["status"]["measured"]["soc"] == 65
    await set_mode(hass, "force_charge")
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == 3000)
    await asyncio.sleep(1.05)
    session = await action(hass, "stop_recording")
    files = await download(marker_api, session)
    assert set(files) == {
        "metadata.json", "configuration.json", "measurements.csv", "commands.jsonl",
        "decisions.jsonl", "events.jsonl", "diagnostics.json", "report.md",
    }
    personal = await download(marker_api, session, variant="personal")
    assert set(personal) == set(files)
    assert json.loads(personal["metadata.json"])["variant"] == "personal"
    assert standard["status"]["stop_id"] is None
    archives = b"".join([*files.values(), *personal.values()])
    assert b"stop_id" not in archives
    for value in (entry.entry_id, "private_", "aabbccddeeff", "127.0.0.1", "hub4/",
                  gx.password, entry.data["mqtt_pin"], session["session_id"]):
        assert value not in json.dumps(standard)
        assert value.encode() not in archives
    meta = json.loads(files["metadata.json"])
    assert meta["format_version"] == 1 and meta["variant"] == "support"
    assert meta["model"] == "Cerbo GX" and meta["firmware"] == "v3.85"
    assert meta["time_zone"] == "UTC" and meta["home_assistant"]
    assert meta["build"]["version"] and len(meta["build"]["sha256"]) == 64
    assert meta["libraries"]["victron-mqtt"] and meta["libraries"]["paho-mqtt"]
    assert meta["units"]["power"] == "W" and "import" in meta["signs"]["grid"]
    assert meta["coverage"]["samples"] == meta["coverage"]["expected_samples"] == 1
    assert meta["profile"] == "high_detail"
    config = json.loads(files["configuration.json"])
    assert config["settings"]["values"]["control_mode"] == "off"
    assert config["baseline"]["battery_power"]["value"] == 0
    [sample] = csv.DictReader(StringIO(files["measurements.csv"].decode()))
    assert float(sample["battery_power"]) == 0 and sample["battery_power_unit"] == "W"
    assert sample["active_limit"] == "" and sample["active_limit_state"] == "missing"
    assert sample["timestamp"] and sample["local_offset"] == "+00:00"

    def rows(name):
        return [json.loads(line) for line in files[name].splitlines()]

    decisions = rows("decisions.jsonl")
    commands = rows("commands.jsonl")
    events = rows("events.jsonl")
    assert any(event["kind"] == "marker" for event in events)
    sent = next(row["data"] for row in commands if row["data"]["role"] == "ram" and row["data"]["transition"] == "sent")
    assert any(row["data"]["command_id"] == sent["command_id"] and row["data"]["transition"] == "confirmed"
               for row in commands)
    decision = next(row["data"] for row in decisions if row["data"]["decision_id"] == sent["decision_id"])
    assert decision["target_setpoint_w"] == 3000
    assert any(row["data"].get("revision") == decision["revision"] and
               row["data"]["values"]["control_mode"] == "force_charge" for row in events)
    sequences = [r["sequence"] for r in decisions + commands + events] + [int(sample["sequence"])]
    assert sorted(sequences) == list(range(session["total_rows"]))
    diagnostic = json.loads(files["diagnostics.json"])
    assert diagnostic["capabilities"]["active_limit"] == "missing"
    assert diagnostic["counters"]["command"] == len(commands)
    assert diagnostic["status"]["connected"]
    assert b"Cerbo GX" in files["report.md"] and b"marker" in files["report.md"]
    assert b"ram confirmed" in files["report.md"] and b"3000 W" in files["report.md"]
    assert b"Home Assistant" in files["report.md"] and b"victron-mqtt" in files["report.md"]


async def preview(client, session, action="preview", **fields):
    async with client.post(EXPORT, json={"session_id": session["session_id"], "action": action, **fields}) as reply:
        assert reply.status == 200 and reply.headers["Cache-Control"] == "no-store"
        return await reply.json()


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_filter_range_with_linked_start_context_and_explicit_notes(controller_hass, gx, marker_api):
    hass = controller_hass
    await setup(hass, gx)
    await action(hass, "start_recording")
    await action(hass, "mark_event", comment="earlier note")
    await set_mode(hass, "force_charge")
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == 3000)
    await asyncio.sleep(1.05)
    await action(hass, "mark_event", comment="selected note <img src=bad>")
    await action(hass, "mark_event", comment="later note")
    session = await action(hass, "stop_recording")
    rows = await recording_rows(hass, session["session_id"])
    earlier, selected, later = [row for row in rows if row["kind"] == "marker"]
    selected_time = selected["timestamp"]
    bounds = {"start": selected_time, "end": selected_time}
    info = await preview(marker_api, session, **bounds)
    assert info["start"] == info["end"] == selected_time
    assert info["counts"] == {"marker": 1}
    assert info["coverage"]["samples"] == info["coverage"]["expected_samples"] == 0
    assert not info["missing_context"]
    for variant, include_notes in (("personal", False), ("support", True), ("support", False)):
        options = {**bounds, "variant": variant, "include_notes": include_notes}
        files = await download(marker_api, session, **options)
        meta = json.loads(files["metadata.json"])
        assert meta["counts"] == info["counts"] and meta["variant"] == variant
        assert meta["start"] == meta["end"] == selected_time
        config = json.loads(files["configuration.json"])
        assert config["settings"]["values"]["control_mode"] == "force_charge"
        assert not config["settings"].get("changes")
        [preceding] = files["decisions.jsonl"].splitlines()
        assert json.loads(preceding)["context"]
        assert json.loads(preceding)["data"]["revision"] == config["settings"]["revision"]
        assert not files["commands.jsonl"]
        assert len(files["measurements.csv"].splitlines()) == 1
        assert json.loads(files["diagnostics.json"])["counters"] == {"marker": 1}
        report = await preview(marker_api, session, action="report", **options)
        assert report["report"] == files["report.md"].decode()
        assert "force_charge" in report["report"] and "<img" not in report["report"]
        assert ("selected note" in report["report"]) is include_notes
        assert (b"selected note" in files["events.jsonl"]) is include_notes
        for secret in (b"earlier note", b"later note"):
            assert secret not in b"".join(files.values())
    expanded = await preview(marker_api, session, **bounds, context_seconds=60)
    assert expanded["start"] == session["started_at"] and expanded["end"] == selected_time
    assert expanded["counts"]["marker"] == 2 and expanded["coverage"]["samples"] == 1
    assert expanded["context_truncated"]
    assert rows == await recording_rows(hass, session["session_id"])


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_legacy_and_unsupported_personal_original(controller_hass, gx, marker_api, tmp_path, notifications):
    """Simulate a store retained across upgrades, then a downgrade to this release."""
    import sqlite3
    import zlib

    from .test_incidents import configure

    hass = controller_hass
    entry = await setup(hass, gx)
    await action(hass, "start_recording")
    await action(hass, "mark_event", comment="personal note")
    await configure(hass, automatic_enabled=True, before_minutes=0, after_minutes=0)
    for conflict in (True, False):
        await gx.control(dess=conflict)
        await wait_for_status(hass, lambda s: bool(s["conflicts"]) == conflict)
        await hass.async_block_till_done()
    session = await action(hass, "stop_recording")
    options = {"session_id": session["session_id"]}
    async with marker_api.post(EXPORT, json={**options, "action": "original"}) as reply:
        assert reply.status == 400

    def change_version(future):
        path = next((tmp_path / ".victron_charge_control").glob("*.sqlite"))
        db = sqlite3.connect(path)
        with db:
            summary = json.loads(db.execute("SELECT summary FROM sessions").fetchone()[0])
            summary.pop("environment", None)
            summary.pop("recording_format", None)
            if future:
                summary["recording_format"] = 99
            raw = json.dumps(summary).encode()
            db.execute("UPDATE sessions SET summary=?", (raw.decode(),))
            last, block = db.execute("SELECT last_row, payload FROM evidence ORDER BY last_row LIMIT 1").fetchone()
            rows = json.loads(zlib.decompress(block))
            rows[0]["data"]["battery_power"]["identifier"] = "private_legacy_token"
            rows[0]["data"]["private_name"] = {"value": "private_legacy_token", "state": "valid"}
            payload = b"future payload" if future else zlib.compress(json.dumps(rows).encode())
            db.execute("UPDATE evidence SET payload=? WHERE last_row=?", (payload, last))
        db.close()
        return raw, payload

    for future in (False, True):
        assert await hass.config_entries.async_unload(entry.entry_id)
        summary, block = await asyncio.to_thread(change_version, future)
        assert await hass.config_entries.async_setup(entry.entry_id)
        if not future:
            for variant in ("support", "personal"):
                files = await download(marker_api, session, variant=variant)
                assert json.loads(files["metadata.json"])["recording_format"] == 0
                assert b"private_" not in b"".join(files.values())
                assert b"personal note" not in b"".join(files.values())
    for method in ("preview", "report", "download"):
        async with marker_api.post(EXPORT, json={**options, "action": method}) as reply:
            assert reply.status == 409 and "Unsupported" in await reply.text()
    assert not (await websocket(hass, "recording_details", **options))["success"]
    original = await download(marker_api, session, action="original")
    assert original["summary.json"] == summary and block in original["evidence.bin"]
    await gx.control(dess=True)
    await wait_for_status(hass, lambda s: s["conflicts"])
    await hass.async_block_till_done()
    assert await download(marker_api, session, action="original") == original
    assert (await action(hass, "recording_status"))["recording_count"] == 2


async def test_invalid_ranges_and_storage_failure_leave_original_intact(controller_hass, gx, marker_api, monkeypatch):
    import shutil

    hass = controller_hass
    await setup(hass, gx)
    await action(hass, "start_recording")
    session = await action(hass, "stop_recording")
    request = {"action": "download", "session_id": session["session_id"]}
    for invalid in (
        {"start": "2027-10-31T02:05"}, {"start": "invalid"}, {"context_seconds": -1},
        {"start": "2099-12-01T10:00Z"}, {"include_notes": "true"}, {"variant": "original"},
    ):
        async with marker_api.post(EXPORT, json=request | invalid) as response:
            assert response.status == 400
    async with marker_api.post(EXPORT, json=request | {"session_id": "0"*32}) as response:
        assert response.status == 404
    with monkeypatch.context() as m:
        space = shutil.disk_usage(".")._replace(free=0)
        m.setattr(shutil, "disk_usage", lambda _: space)
        async with marker_api.post(EXPORT, json=request) as response:
            assert response.status == 507
    assert (await download(marker_api, session))["events.jsonl"]


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_confirmation_retains_prior_request_and_revision_through_a_new_decision(controller_hass, gx, marker_api):
    hass = controller_hass
    await setup(hass, gx)
    await action(hass, "start_recording")
    await gx.control(write_mode="delay")
    await set_mode(hass, "force_charge")
    await wait_for_status(hass, lambda s: s["commands"].get("ram", {}).get("state") == "sent")
    await gx.control(soc=61)
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == 3000)
    session = await action(hass, "stop_recording")
    rows = await recording_rows(hass, session["session_id"])
    confirmation = next(row for row in rows if row["kind"] == "command" and row["data"]["role"] == "ram"
                        and row["data"]["transition"] == "confirmed")
    files = await download(marker_api, session, start=confirmation["timestamp"], end=confirmation["timestamp"])
    decisions = [json.loads(row) for row in files["decisions.jsonl"].splitlines()]
    commands = [json.loads(row) for row in files["commands.jsonl"].splitlines()]
    assert any(r["data"]["transition"] == "sent" and r["context"] for r in commands)
    assert all(r["data"]["command_id"] == confirmation["data"]["command_id"] for r in commands)
    decision = next(r for r in decisions if r["data"]["decision_id"] == confirmation["data"]["decision_id"])
    assert decision["context"]
    assert decision["data"]["revision"].encode() in files["events.jsonl"]
    assert json.loads(files["metadata.json"])["counts"] == {"command": 1}


async def test_interrupted_finalization_exports_only_committed_evidence(
    controller_hass, gx, marker_api, tmp_path, monkeypatch,
):
    import shutil

    from dev.gx.tests.test_protocol import traffic

    hass = controller_hass
    entry = await setup(hass, gx)
    started = await action(hass, "start_recording", profile="long_term")
    private = tmp_path / ".victron_charge_control"
    interrupted = tmp_path / "interrupted"
    disk_usage = shutil.disk_usage

    def snapshot_during_stop(path):
        # Capture the on-disk state before the final batch is written. Let HA
        # finish normally, then restart from the snapshot as after a power cut.
        if path == private and not interrupted.exists():
            shutil.copytree(private, interrupted)
        return disk_usage(path)

    with monkeypatch.context() as m:
        m.setattr(shutil, "disk_usage", snapshot_during_stop)
        await action(hass, "stop_recording")
    assert await hass.config_entries.async_unload(entry.entry_id)
    private.rename(tmp_path / "completed")
    interrupted.rename(private)
    assert await hass.config_entries.async_setup(entry.entry_id)

    recovered = await action(hass, "recording_status")
    assert recovered["session_id"] == started["session_id"]
    assert recovered["reason"] == "interrupted" and not recovered["active"]
    files = await download(marker_api, recovered)
    assert json.loads(files["metadata.json"])["coverage"]["unknown_loss"]
    assert json.loads(files["configuration.json"])["baseline"]["soc"]["value"] == 65
    assert not any(path.startswith("W/") for _, path in traffic(gx))


@pytest.mark.parametrize("utc_start,local_start,local_end,later_start", [
    pytest.param(
        "2027-10-31T00:29:00Z", "2027-10-31T02:29:00+02:00", "2027-10-31T02:30:00+02:00",
        "2027-10-31T02:29:00+01:00", id="repeated-hour",
    ),
    pytest.param(
        "2027-12-31T22:59:30Z", "2027-12-31T23:59:30+01:00", "2028-01-01T00:00:30+01:00",
        "2028-01-01T00:00:00+01:00", id="local-midnight",
    ),
])
async def test_gap_counts_are_clipped_across_local_time_boundaries(
    controller_hass, gx, marker_api, utc_start, local_start, local_end, later_start,
):
    from datetime import datetime, timedelta
    from unittest.mock import patch

    hass = controller_hass
    hass.config.time_zone = "Europe/Berlin"
    entry = await setup(hass, gx)
    first = datetime.fromisoformat(utc_start)
    with patch("homeassistant.util.dt.utcnow", return_value=first):
        await action(hass, "start_recording", duration_minutes=120, profile="standard")
        await action(hass, "mark_event", comment="early")
        assert await hass.config_entries.async_unload(entry.entry_id)
    with patch("homeassistant.util.dt.utcnow", return_value=first + timedelta(hours=1)):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await action(hass, "mark_event", comment="late")
        session = await action(hass, "stop_recording")
        bounds = {"start": local_start, "end": local_end}
        files = await download(marker_api, session, include_notes=True, **bounds)
        assert b"early" in files["events.jsonl"] and b"late" not in files["events.jsonl"]
        meta = json.loads(files["metadata.json"])
        assert meta["time_zone"] == "Europe/Berlin" and meta["coverage"]["unknown_loss"]
        assert datetime.fromisoformat(meta["start"]) == first
        assert datetime.fromisoformat(meta["end"]) == first + timedelta(minutes=1)
        assert meta["coverage"]["expected_samples"] == meta["coverage"]["dropped_samples"] == 12
        gaps = [json.loads(line) for line in files["events.jsonl"].splitlines() if json.loads(line)["kind"] == "gap"]
        assert gaps[0]["data"]["to_seconds"] == 60 and gaps[0]["data"]["dropped_samples"] == 12
        later = await download(marker_api, session, include_notes=True, start=later_start)
        assert b"early" not in later["events.jsonl"] and b"late" in later["events.jsonl"]


@pytest.mark.parametrize("gx", [{"reports": {**OPTIMIZED, "platform/0/ProductName": "Private router"}}], indirect=True)
async def test_ring_and_environment_filtering_survive_reload(controller_hass, gx, marker_api, tmp_path):
    import sqlite3

    hass = controller_hass
    entry = await setup(hass, gx)
    assert (await websocket(hass, action="configure", ring_enabled=True))["success"]
    await action(hass, "mark_event", comment="ring note")
    session = await action(hass, "save_ring_buffer")
    assert "environment" not in session
    assert await hass.config_entries.async_unload(entry.entry_id)

    def simulate_extra_metadata():
        path = next((tmp_path / ".victron_charge_control").glob("*.sqlite"))
        db = sqlite3.connect(path)
        with db:
            summary = json.loads(db.execute("SELECT summary FROM sessions").fetchone()[0])
            env = summary["environment"]
            env.update(pin="private_pin", firmware="v3.85~2 private suffix")
            env["build"].update(token="private_token", tag="private_tag")
            env["libraries"]["plugin"] = "private_plugin"
            db.execute("UPDATE sessions SET summary=?", (json.dumps(summary),))
        db.close()

    await asyncio.to_thread(simulate_extra_metadata)
    assert await hass.config_entries.async_setup(entry.entry_id)
    for variant in ("support", "personal"):
        files = await download(marker_api, session, variant=variant, include_notes=True)
        meta = json.loads(files["metadata.json"])
        assert meta["model"] == "Unknown" and meta["firmware"] == "v3.85~2"
        assert b"private" not in b"".join(files.values()).replace(b"private_note", b"")
        assert b"ring note" in files["report.md"]


async def test_storage_stall_keeps_control_available_and_rejects_parallel_exports(
    controller_hass, gx, marker_api, monkeypatch,
):
    import shutil
    from threading import Event

    from dev.gx.tests.test_protocol import eventually, traffic

    hass = controller_hass
    await setup(hass, gx)
    await action(hass, "start_recording")
    session = await action(hass, "stop_recording")
    body = {"session_id": session["session_id"], "action": "download"}
    blocked, resume = Event(), Event()

    def stall(path):
        blocked.set()
        resume.wait(3)
        raise OSError("private storage failure")

    with monkeypatch.context() as m:
        m.setattr(shutil, "disk_usage", stall)
        request = asyncio.create_task(marker_api.post(EXPORT, json=body))
        try:
            await eventually(blocked.is_set)
            async with marker_api.post(EXPORT, json=body) as reply:
                assert reply.status == 429
            await gx.control(soc=61)
            await eventually(lambda: hass.states.is_state("sensor.victron_charge_control_battery_soc", "61"))
            assert not any(path.startswith("W/") for _, path in traffic(gx))
        finally:
            resume.set()
        async with await request as reply:
            assert reply.status == 503 and "private" not in await reply.text()
    assert await download(marker_api, session)


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_manual_capture_keeps_active_ring_context_and_only_in_window_watchdog(
    controller_hass, gx, marker_api,
):
    hass = controller_hass
    await setup(hass, gx)
    assert (await websocket(hass, action="configure", ring_enabled=True))["success"]
    await set_mode(hass, "force_charge")
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == 3000)
    await action(hass, "start_recording")
    await gx.control(lost_soc=True)
    await wait_for_status(hass, lambda s: s["latched"] and not s["cleanup"])
    await action(hass, "mark_event")
    session = await action(hass, "stop_recording")
    full = await download(marker_api, session)
    commands = [json.loads(row) for row in full["commands.jsonl"].splitlines()]
    assert any(r["context"] and r["data"]["role"] == "ram" and r["data"]["effective"] == 3000 for r in commands)
    meta = json.loads(full["metadata.json"])
    assert meta["severity"]["critical"] > 0
    assert json.loads(full["diagnostics.json"])["last_watchdog"]["data"]["latched"]
    events = [json.loads(row) for row in full["events.jsonl"].splitlines()]
    settings = [row["data"] for row in events if row["context"] and row["kind"] == "settings"]
    assert settings[-1]["values"]["control_mode"] == "force_charge"
    assert all("changes" not in revision for revision in settings)
    marker = next(r for r in events if r["kind"] == "marker")
    portion = await download(marker_api, session, start=marker["timestamp"])
    assert json.loads(portion["diagnostics.json"])["last_watchdog"] is None
    assert not json.loads(portion["metadata.json"])["severity"]
    assert b"Unavailable GX readings" not in portion["report.md"]


async def test_export_rejects_an_outdated_card_preview(controller_hass, gx, marker_api):
    hass = controller_hass
    await setup(hass, gx)
    await action(hass, "start_recording")
    session = await action(hass, "stop_recording")
    options = {"session_id": session["session_id"], "expected_rows": session["total_rows"] - 1}
    for method in ("preview", "report", "download"):
        async with marker_api.post(EXPORT, json={**options, "action": method}) as reply:
            assert reply.status == 412
    assert await download(marker_api, session, expected_rows=session["total_rows"])


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
@pytest.mark.parametrize("history", [False, True])
async def test_export_grouped_automatic_incident_and_sampling_intervals(
    controller_hass, gx, marker_api, notifications, history,
):
    from .test_incidents import configure, saved

    hass = controller_hass
    await setup(hass, gx)
    await configure(
        hass, automatic_enabled=True, ring_enabled=history, before_minutes=5 if history else 0,
        after_minutes=0, profile="standard",
    )
    if history:
        await asyncio.sleep(1.05)
    await gx.control(lost_soc=True)
    await wait_for_status(hass, lambda s: "soc" in s["required_unavailable"])
    session = await saved(hass)
    await gx.control(lost_soc=False)
    await wait_for_status(hass, lambda s: not s["required_unavailable"])
    await hass.async_block_till_done()
    files = await download(marker_api, session)
    meta = json.loads(files["metadata.json"])
    assert meta["profile"] == "standard" and meta["interval_seconds"] == 5
    assert meta["build"]["version"] and meta["firmware"]
    assert meta["coverage"]["samples"] == meta["coverage"]["expected_samples"] == int(history)
    if history:
        assert meta["history_interval_seconds"] == 1 and meta["history_seconds"] >= 1
    events = [json.loads(row) for row in files["events.jsonl"].splitlines()]
    incidents = [r["data"] for r in events if r["kind"] == "incident"]
    assert [r["phase"] for r in incidents] == ["trigger", "recovered"]
    assert all(r["fault"] == "required_sensor" and r["version"] == 1 for r in incidents)
    assert incidents[0]["incident_id"] == incidents[1]["incident_id"] == session["incidents"][0]["incident_id"]
    assert any(r["data"].get("reason") == "cooldown" for r in events)
    assert b"required_sensor" in files["report.md"] and b"recovered" in files["report.md"]


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
@pytest.mark.parametrize("history", [4.1234567, 4.1234568])
async def test_restart_gap_matches_live_profile_after_ring_history(
    controller_hass, gx, marker_api, monkeypatch, history,
):
    from datetime import datetime, timedelta
    from unittest.mock import patch

    from .test_incidents import configure

    hass = controller_hass
    entry = await setup(hass, gx)
    clock = hass.loop.time
    # Fix the fractional ring prefix independently of the host's monotonic clock.
    monkeypatch.setattr(hass.loop, "time", lambda: 10)
    await configure(hass, ring_enabled=True, automatic_enabled=True, after_minutes=0)
    monkeypatch.setattr(hass.loop, "time", lambda: 10 + history)
    started = await action(hass, "start_recording", duration_minutes=15, profile="standard")
    start = clock()
    monkeypatch.setattr(hass.loop, "time", lambda: 10 + history + (clock() - start))
    await gx.control(dess=True)
    await wait_for_status(hass, lambda s: s["conflicts"])
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(entry.entry_id)
    monkeypatch.setattr(hass.loop, "time", clock)
    live = datetime.fromisoformat(started["started_at"])
    with patch("homeassistant.util.dt.utcnow", return_value=live + timedelta(seconds=10)):
        assert await hass.config_entries.async_setup(entry.entry_id)
        session = await action(hass, "stop_recording")
    assert session["history_seconds"] == pytest.approx(history)
    for low, high, expected in ((5, 5, 1), (10, 10, 1), (5, 10, 2), (5.000001, 9.999999, 0)):
        bounds = {"start": (live + timedelta(seconds=low)).isoformat(),
                  "end": (live + timedelta(seconds=high)).isoformat()}
        info = await preview(marker_api, session, **bounds)
        assert info["coverage"]["dropped_samples"] == expected
        files = await download(marker_api, session, **bounds)
        assert json.loads(files["metadata.json"])["coverage"] == info["coverage"]
        events = [json.loads(row) for row in files["events.jsonl"].splitlines()]
        [gap] = [row["data"] for row in events if row["kind"] == "gap"]
        assert gap["reason"] == "restart" and gap["dropped_samples"] == expected
