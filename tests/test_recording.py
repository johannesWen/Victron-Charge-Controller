"""Diagnostic recording through Home Assistant actions and authenticated card requests."""

import asyncio
from datetime import datetime, timedelta
import json
import shutil
from threading import Event
from unittest.mock import MagicMock, patch

import pytest
import voluptuous as vol
from homeassistant.components.websocket_api import ActiveConnection
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Context
from homeassistant.exceptions import ServiceValidationError, Unauthorized
from homeassistant.helpers.service import async_get_all_descriptions
from homeassistant.helpers.translation import async_get_translations

from custom_components.victron_charge_control import recording_store
from custom_components.victron_charge_control.const import DOMAIN

from .test_gx_actions import bound_entry
from .test_gx_flow import controller_hass as controller_hass, gx as gx, gx_entry


async def action(hass, service, *, context=None, **data):
    return await hass.services.async_call(
        DOMAIN, service, data, context=context, blocking=True, return_response=True
    )


async def websocket(hass, command="recording", *, user=None, response_timeout=3, **fields):
    response = asyncio.get_running_loop().create_future()
    connection = ActiveConnection(
        MagicMock(), hass, response.set_result,
        user or MagicMock(is_active=True, is_admin=True), None, None,
    )
    connection.async_handle({"id": 1, "type": f"{DOMAIN}/{command}", **fields})
    message = await asyncio.wait_for(response, response_timeout)
    return json.loads(message) if isinstance(message, (str, bytes)) else message


async def recording_rows(hass, session_id, *, limit=100):
    rows = []
    offset = 0
    while offset is not None:
        page = await websocket(hass, "recording_details", session_id=session_id, limit=limit, offset=offset)
        assert page["success"]
        rows.extend(page["result"]["rows"])
        offset = page["result"]["next_offset"]
    return rows


async def test_manual_recording_and_conflicting_actions(controller_hass, gx):
    hass = controller_hass
    async with bound_entry(hass, gx):
        idle = await action(hass, "recording_status")
        assert not idle["active"]
        assert idle["profile"] == "high_detail" and idle["duration_minutes"] == 60
        assert idle["recording_count"] == idle["storage_bytes"] == 0
        with pytest.raises(ServiceValidationError, match="No active"):
            await action(hass, "stop_recording")
        started = await action(hass, "start_recording", duration_minutes=15, profile="standard")
        assert started["active"] and started["session_id"]
        assert started["profile"] == "standard"
        assert datetime.fromisoformat(started["deadline"]) - datetime.fromisoformat(
            started["started_at"]
        ) == timedelta(minutes=15)
        assert 899 <= started["remaining_seconds"] <= 900
        with pytest.raises(ServiceValidationError, match="already"):
            await action(hass, "start_recording")
        assert (await action(hass, "recording_status"))["session_id"] == started["session_id"]
        saved = await action(hass, "stop_recording")
        assert not saved["active"] and saved["session_id"] == started["session_id"]
        assert saved["size_bytes"] > 0 and saved["recording_count"] == 1
        assert saved["reason"] == "stopped"
    for service in ("start_recording", "stop_recording", "recording_status"):
        assert not hass.services.has_service(DOMAIN, service)


async def test_two_cards_share_defaults_and_can_inspect_after_reload(controller_hass, gx):
    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        initial = (await websocket(hass))["result"]
        assert initial["settings"].items() >= {"duration_minutes": 60, "profile": "high_detail"}.items()
        assert initial["recordings"] == []
        assert (await websocket(hass, action="configure", duration_minutes=1440))["success"]
        started = (await websocket(hass, action="start", profile="long_term"))["result"]
        settings = initial["settings"] | {"duration_minutes": 1440, "profile": "long_term"}
        assert started["settings"] == settings
        session = started["status"]["session_id"]
        duplicate = await websocket(hass, action="start", duration_minutes=15)
        assert duplicate["error"]["code"] == "recording_already_running"
        assert (await websocket(hass))["result"]["status"]["session_id"] == session
        assert (await websocket(hass, action="stop"))["success"]
        assert await hass.config_entries.async_reload(entry.entry_id)
        saved = (await websocket(hass))["result"]
        assert saved["settings"] == settings
        [summary] = saved["recordings"]
        assert summary["session_id"] == session and summary["reason"] == "stopped"
        page = (await websocket(hass, "recording_details", session_id=session, limit=1))["result"]
        [baseline] = page["rows"]
        assert baseline["kind"] == "baseline" and baseline["sequence"] == 0
        assert baseline["data"] and baseline["elapsed_seconds"] == 0
        assert datetime.fromisoformat(baseline["timestamp"]).utcoffset() == timedelta(0)
        assert baseline["local_offset"] == "+00:00"
        started = await action(hass, "start_recording")
        assert started["profile"] == "long_term" and started["duration_minutes"] == 1440


@pytest.mark.parametrize("profile,interval,delay", [
    ("high_detail", 1, 0), ("standard", 5, 0), ("long_term", 30, 0), ("long_term", 30, 28),
])
async def test_profile_captures_rows_and_reports_missed_intervals(
    controller_hass, gx, monkeypatch, profile, interval, delay
):
    """Advance the scheduler past missed deadlines without a browser attached."""
    hass = controller_hass
    async with bound_entry(hass, gx):
        now = hass.loop.time
        jump = 0
        monkeypatch.setattr(hass.loop, "time", lambda: now() + jump)
        started = await action(hass, "start_recording", duration_minutes=15, profile=profile)
        jump = interval * 3
        await asyncio.sleep(.02)
        active = await action(hass, "recording_status")
        assert active["samples"] == 1
        assert active["expected_samples"] == 3 and active["dropped_samples"] == 2
        jump = 900 + delay
        for _ in range(100):
            await asyncio.sleep(.01)
            finished = (await websocket(hass))["result"]
            if not finished["status"]["active"]:
                break
        [summary] = finished["recordings"]
        assert summary["reason"] == "completed" and summary["duration_seconds"] == 900
        # A late callback must not backdate the post-deadline state as a final sample.
        samples = 1 if delay else 2
        assert summary["samples"] == samples and summary["expected_samples"] == 900 // interval
        assert summary["dropped_samples"] == summary["expected_samples"] - samples
        rows = await recording_rows(hass, started["session_id"], limit=2)
        assert len(rows) == summary["total_rows"]
        assert [row["sequence"] for row in rows] == list(range(len(rows)))
        assert [row["kind"] for row in rows if row["kind"] in {"baseline", "sample", "gap"}] == [
            "baseline", "gap", "sample", "gap"
        ] + ([] if delay else ["sample"])
        [first, last] = [row for row in rows if row["kind"] == "gap"]
        assert first["data"]["dropped_samples"] == 2
        assert last["data"]["dropped_samples"] == 900 // interval - samples - 2
        assert all(row["data"] for row in rows)


async def test_active_admin_only_and_limited_automation_results(controller_hass, gx):
    hass = controller_hass
    owner = await hass.auth.async_create_user("Operator")
    viewer = await hass.auth.async_create_user("Viewer")
    async with bound_entry(hass, gx):
        assert (await websocket(hass, user=owner))["success"]
        admin = Context(user_id=owner.id)
        assert not (await action(hass, "recording_status", context=admin))["active"]
        owner.is_active = False
        for user in (owner, viewer):
            for operation in ("status", "configure", "start", "stop", "save", "mark"):
                denied = await websocket(hass, user=user, action=operation)
                assert denied["error"]["code"] == "unauthorized"
            denied = await websocket(hass, "recording_details", user=user, session_id="0" * 32)
            assert denied["error"]["code"] == "unauthorized"
            for service in ("recording_status", "start_recording", "stop_recording", "mark_event", "save_ring_buffer"):
                with pytest.raises(Unauthorized):
                    await action(hass, service, context=Context(user_id=user.id))
        automation = Context(parent_id="automation")
        for service in ("start_recording", "recording_status", "stop_recording"):
            result = await action(hass, service, context=automation)
            assert result["active"] == (service != "stop_recording")
            assert not any(isinstance(v, (list, dict)) for v in result.values())
            assert gx.password not in json.dumps(result)
    assert (await websocket(hass))["error"]["code"] == "not_found"


async def test_ha_action_descriptions_and_field_validation(controller_hass, gx):
    hass = controller_hass
    async with bound_entry(hass, gx):
        services = (await async_get_all_descriptions(hass))[DOMAIN]
        translations = await async_get_translations(hass, "en", "services", [DOMAIN])
        for service, fields in (
            ("start_recording", {"duration_minutes", "profile"}),
            ("stop_recording", set()),
            ("recording_status", set()),
            ("mark_event", {"comment"}),
            ("save_ring_buffer", {"lookback_minutes"}),
        ):
            assert set(services[service]["fields"]) == fields
            key = f"component.{DOMAIN}.services.{service}"
            assert translations[f"{key}.name"] and translations[f"{key}.description"]
            for field in fields:
                assert translations[f"{key}.fields.{field}.description"]
        for invalid in (
            {"duration_minutes": 14}, {"duration_minutes": 1441},
            {"duration_minutes": 15.5}, {"duration_minutes": True},
            {"profile": "custom"}, {"profile": ["standard"]}, {"session_id": "../private"},
        ):
            with pytest.raises(vol.Invalid):
                await action(hass, "start_recording", **invalid)
            assert (await websocket(hass, action="start", **invalid))["error"]["code"] == "invalid_format"
        assert not (await websocket(hass, action="stop", duration_minutes=25))["success"]
        assert not (await websocket(hass, "recording_details", session_id="0" * 32))["success"]
        assert not (await websocket(hass, "recording_details", session_id="0" * 32, limit=101))["success"]
        assert not (await action(hass, "recording_status"))["active"]


async def test_space_checks_and_failed_writes_preserve_prior_rows(controller_hass, gx, tmp_path):

    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        await action(hass, "recording_status")
        private = tmp_path / f".{DOMAIN}"
        assert not private.exists()
        full = shutil.disk_usage(tmp_path)._replace(free=0)
        with patch("shutil.disk_usage", return_value=full):
            with pytest.raises(ServiceValidationError, match="Insufficient"):
                await action(hass, "start_recording")
            idle = await action(hass, "recording_status")
            assert not idle["active"] and idle["last_error"] == "Insufficient recording space"
            assert idle["last_error_code"] == "recording_insufficient_space"
            assert not list(private.glob("*"))
        started = await action(hass, "start_recording")
        assert not started["last_error"]
        assert private.stat().st_mode & 0o077 == 0
        with patch("shutil.disk_usage", side_effect=OSError("private-error")):
            saved = await action(hass, "stop_recording")
            assert not saved["active"] and saved["reason"] == "error"
            assert saved["unknown_loss"] and saved["last_error"] == "Recording storage unavailable"
            assert "private-error" not in str(saved)
        assert await hass.config_entries.async_reload(entry.entry_id)
        [partial] = (await websocket(hass))["result"]["recordings"]
        assert partial["unknown_loss"] and partial["reason"] == "interrupted"
        details = await websocket(hass, "recording_details", session_id=started["session_id"])
        assert details["result"]["rows"][0]["kind"] == "baseline"


async def test_backpressure_sheds_events_and_status_stays_responsive(controller_hass, gx, monkeypatch):
    """Hold only diagnostic storage while repeated source reports arrive."""
    hass = controller_hass
    source = "sensor.local_meter"
    hass.states.async_set(source, "100", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.epex_spot", "5", {"unit_of_measurement": "ct/kWh"})
    await hass.config_entries.async_add(gx_entry(
        gx, binding={"settings": "0", "hub4": "0"}, epex_spot_entity="sensor.epex_spot",
        grid_power_entity=source,
    ))
    now = hass.loop.time
    jump = 0
    monkeypatch.setattr(hass.loop, "time", lambda: now() + jump)
    await action(hass, "start_recording", duration_minutes=15)
    disk_usage = shutil.disk_usage
    stalled, resume = Event(), Event()

    def slow_disk(path):
        if str(path).endswith(f".{DOMAIN}"):
            stalled.set()
            resume.wait(5)
        return disk_usage(path)

    with patch("shutil.disk_usage", slow_disk):
        try:
            for _ in range(80):
                hass.states.async_set(source, "100", {"unit_of_measurement": "W"})
            assert await asyncio.to_thread(stalled.wait, 2)
            for _ in range(300):
                hass.states.async_set(source, "100", {"unit_of_measurement": "W"})
            await asyncio.sleep(.02)
            active = await asyncio.wait_for(action(hass, "recording_status"), .5)
            assert active["active"] and active["dropped_events"] > 0
            stop = asyncio.create_task(action(hass, "stop_recording"))
            await asyncio.sleep(.02)
            # Later reports and a deadline crossed while saving cannot extend the session.
            hass.states.async_set(source, "999", {"unit_of_measurement": "W"})
            jump = 901
            await asyncio.sleep(.02)
        finally:
            resume.set()
    saved = await stop
    assert saved["reason"] == "stopped" and saved["duration_seconds"] < 1
    assert saved["expected_samples"] == 0
    assert saved["dropped_events"] == active["dropped_events"]
    assert not saved["unknown_loss"]
    rows = await recording_rows(hass, saved["session_id"])
    gaps = [row["data"] for row in rows if row["kind"] == "gap"]
    assert sum(gap["dropped_events"] for gap in gaps) == saved["dropped_events"]
    assert all(gap["from_seconds"] <= gap["to_seconds"] for gap in gaps)


async def test_sqlite_page_limit_preserves_saved_recordings(controller_hass, gx, tmp_path, monkeypatch):
    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        await action(hass, "start_recording")
        saved = await action(hass, "stop_recording")
        rows = await recording_rows(hass, saved["session_id"])
        # One byte of headroom passes the preflight but permits no additional SQLite page.
        cap = saved["storage_bytes"] + 1
        monkeypatch.setattr(recording_store, "MAX_BYTES", cap)
        ample = shutil.disk_usage(tmp_path)._replace(free=1_000_000_000)
        with patch("shutil.disk_usage", return_value=ample):
            with pytest.raises(ServiceValidationError, match="Recording storage unavailable"):
                for _ in range(10):
                    await action(hass, "start_recording")
                    await action(hass, "stop_recording")
        assert await hass.config_entries.async_reload(entry.entry_id)
        assert (await action(hass, "recording_status"))["storage_bytes"] < cap
        assert await recording_rows(hass, saved["session_id"]) == rows


async def test_catalog_limit_replaces_oldest_eligible_recording(controller_hass, gx):
    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        sessions = []
        for _ in range(21):
            sessions.append((await action(hass, "start_recording"))["session_id"])
            await action(hass, "stop_recording")
        assert await hass.config_entries.async_reload(entry.entry_id)
        result = (await websocket(hass))["result"]
        assert [row["session_id"] for row in result["recordings"]] == sessions[:0:-1]


async def test_untrusted_recording_directory_refuses_reads_and_writes(controller_hass, gx, tmp_path):
    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        await action(hass, "start_recording")
        await action(hass, "stop_recording")
        private = tmp_path / f".{DOMAIN}"
        private.chmod(0o755)
        assert await hass.config_entries.async_reload(entry.entry_id)
        status = await action(hass, "recording_status")
        assert not status["active"] and status["last_error"] == "Recording storage unavailable"
        with pytest.raises(ServiceValidationError, match="Recording storage unavailable"):
            await action(hass, "start_recording")
        private.chmod(0o700)
        assert not (await action(hass, "recording_status"))["last_error"]


async def test_shutdown_marks_interruption_and_prevents_new_starts(controller_hass, gx):
    hass = controller_hass
    async with bound_entry(hass, gx):
        await action(hass, "start_recording")
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
        await hass.async_block_till_done()
        interrupted = (await websocket(hass))["result"]["status"]
        assert not interrupted["active"] and interrupted["reason"] == "interrupted"
        assert not (await websocket(hass, action="start"))["success"]
