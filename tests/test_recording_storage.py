"""Recording management and recovery through HA and the simulated GX."""

import asyncio
from datetime import datetime, timedelta
import shutil
import sqlite3
from unittest.mock import MagicMock, patch

import pytest
from homeassistant.exceptions import ServiceValidationError

from custom_components.victron_charge_control.const import DOMAIN
from dev.gx.tests.test_protocol import connection, eventually, traffic

from .test_gx_actions import MODE, OPTIMIZED, bound_entry, notifications as notifications, set_mode, status
from .test_gx_flow import controller_hass as controller_hass, gx as gx
from .test_recording import action, recording_rows, websocket


async def test_retention_settings_are_validated_and_shared(controller_hass, gx):
    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        for key, default, low, high in [
            ("retention_days", 7, 1, 30),
            ("storage_limit_mb", 500, 100, 2000),
            ("recording_limit", 20, 1, 100),
        ]:
            assert (await websocket(hass))["result"]["settings"][key] == default
            for value in (low - 1, high + 1, low + .5, True):
                result = await websocket(hass, action="configure", **{key: value})
                assert result["error"]["code"] == "invalid_format"
            for value in (low, high):
                assert (await websocket(hass, action="configure", **{key: value}))["success"]
                assert (await websocket(hass))["result"]["settings"][key] == value
        assert await hass.config_entries.async_reload(entry.entry_id)
        settings = (await websocket(hass))["result"]["settings"]
        assert settings["retention_days"] == 30
        assert settings["storage_limit_mb"] == 2000
        assert settings["recording_limit"] == 100


async def manage(hass, operation, session_id, **kwargs):
    return await websocket(hass, "recording_manage", action=operation, session_id=session_id, **kwargs)


async def test_protect_and_confirm_deletion_only_for_active_admin(controller_hass, gx):
    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        session_id = (await action(hass, "start_recording"))["session_id"]
        for operation in ("protect", "unprotect", "delete"):
            denied = await manage(hass, operation, session_id, confirm=True)
            assert denied["error"]["code"] == "recording_not_found"
        await action(hass, "stop_recording")
        for operation in ("protect", "unprotect", "delete"):
            for user in [MagicMock(is_admin=True, is_active=False), MagicMock(is_admin=False, is_active=True)]:
                denied = await manage(hass, operation, session_id, user=user, confirm=True)
                assert denied["error"]["code"] == "unauthorized"
        protected = (await manage(hass, "protect", session_id))["result"]["recordings"]
        assert protected[0]["protected"]
        assert await hass.config_entries.async_reload(entry.entry_id)
        assert (await websocket(hass))["result"]["recordings"][0]["protected"]
        assert not (await manage(hass, "unprotect", session_id))["result"]["recordings"][0]["protected"]
        for kwargs in ({}, {"confirm": False}, {"confirm": "yes"}):
            assert not (await manage(hass, "delete", session_id, **kwargs))["success"]
        assert await recording_rows(hass, session_id)
        assert not (await manage(hass, "delete", session_id, confirm=True))["result"]["recordings"]
        assert not (await websocket(hass, "recording_details", session_id=session_id))["success"]


async def test_protection_counts_against_limit_and_reports_pressure(controller_hass, gx, notifications):
    hass = controller_hass
    async with bound_entry(hass, gx):
        first = (await action(hass, "start_recording"))["session_id"]
        await action(hass, "stop_recording")
        await manage(hass, "protect", first)
        await action(hass, "start_recording")
        await action(hass, "stop_recording")
        latest = (await action(hass, "start_recording"))["session_id"]
        limited = (await websocket(hass, action="configure", recording_limit=2))["result"]
        assert limited["status"]["active"] and limited["status"]["session_id"] == latest
        assert [item["session_id"] for item in limited["recordings"]] == [first]
        await action(hass, "stop_recording")
        await manage(hass, "protect", latest)
        with pytest.raises(ServiceValidationError, match="Protected"):
            await action(hass, "start_recording")
        assert any("Protected" in n["message"] for n in notifications.values())
        assert (await action(hass, "recording_status"))["last_error_code"] == "recording_protected_limit"
        await manage(hass, "unprotect", latest)
        await action(hass, "start_recording")
        await action(hass, "stop_recording")
        assert await recording_rows(hass, first)
        assert not (await websocket(hass, "recording_details", session_id=latest))["success"]


@pytest.mark.parametrize("delay", [121, 901])
async def test_manual_deadline_survives_reload_with_explicit_gap(controller_hass, gx, delay):
    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        started = await action(hass, "start_recording", duration_minutes=15, profile="standard")
        assert await hass.config_entries.async_unload(entry.entry_id)
        now = datetime.fromisoformat(started["started_at"]) + timedelta(seconds=delay)
        with patch("homeassistant.util.dt.utcnow", return_value=now):
            assert await hass.config_entries.async_setup(entry.entry_id)
            restored = await action(hass, "recording_status")
            assert restored["session_id"] == started["session_id"]
            assert restored["deadline"] == started["deadline"]
            assert restored["active"] == (delay < 900)
            assert restored["remaining_seconds"] == max(0, 900 - delay)
            assert restored["expected_samples"] == restored["dropped_samples"] == min(delay, 900) // 5
            if restored["active"]:
                await action(hass, "stop_recording")
            rows = await recording_rows(hass, started["session_id"])
            assert rows[0]["kind"] == "baseline"
            [gap] = [row for row in rows if row["kind"] == "gap"]
            assert gap["data"]["reason"] == "restart" and gap["data"]["unknown_loss"]
            assert gap["data"]["to_seconds"] == min(delay, 900)
            assert [r["sequence"] for r in rows] == list(range(len(rows)))
            assert (await status(hass))["mode"] == "off"
            assert not any(path.startswith("W/") for _, path in traffic(gx))


@pytest.mark.parametrize("finished", [False, True])
async def test_corrupted_tail_restores_only_intact_evidence(controller_hass, gx, tmp_path, finished):
    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        started = await action(hass, "start_recording")
        await asyncio.sleep(1.1)
        assert (await action(hass, "recording_status"))["samples"] == 1
        if finished:
            await action(hass, "stop_recording")
            await manage(hass, "protect", started["session_id"])
        await hass.config_entries.async_unload(entry.entry_id)

        def damage_tail():
            # Inject a media fault into the tail after the first committed block.
            path = next((tmp_path / f".{DOMAIN}").glob("*.sqlite"))
            with sqlite3.connect(path) as db:
                db.execute("UPDATE evidence SET payload = x'789c' WHERE last_row > (SELECT MIN(last_row) FROM evidence)")
            db.close()

        await asyncio.to_thread(damage_tail)
        assert await hass.config_entries.async_setup(entry.entry_id)
        saved = await action(hass, "recording_status")
        assert not saved["active"] and saved["unknown_loss"]
        assert saved["protected"] == finished
        assert saved["samples"] == 0 and saved["expected_samples"] == saved["dropped_samples"] == 1
        assert saved["reason"] == "interrupted" and saved["duration_seconds"] < 1
        rows = await recording_rows(hass, started["session_id"])
        assert len(rows) == saved["total_rows"]
        assert rows[0]["kind"] == "baseline"


async def test_expired_recordings_cleaned_on_reload_except_protected(controller_hass, gx):
    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        for index in range(2):
            started = await action(hass, "start_recording")
            await action(hass, "stop_recording")
            if not index:
                first = started["session_id"]
                await manage(hass, "protect", first)
        later = datetime.fromisoformat(started["started_at"]) + timedelta(days=8)
        with patch("homeassistant.util.dt.utcnow", return_value=later):
            assert await hass.config_entries.async_reload(entry.entry_id)
            summaries = (await websocket(hass))["result"]["recordings"]
            assert [item["session_id"] for item in summaries] == [first]
            assert not (await manage(hass, "unprotect", first))["result"]["recordings"]


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_recovery_preserves_conflict_stop_and_schedule(controller_hass, gx):
    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        await hass.services.async_call(DOMAIN, "set_blocked_charging_hours", {"hours": [23]}, blocking=True)
        await eventually(lambda: hass.states.is_state("sensor.victron_charge_control_blocked_charging_hours", "23"))
        await set_mode(hass, "manual")
        async with connection(gx, "test-recovery") as publisher:
            publisher.publish("N/aabbccddeeff/system/0/DynamicEss/ChargeControlAcquired", '{"value":1}')
            await eventually(lambda: hass.states.is_state(MODE, "off"))
        stopped = await status(hass)
        assert stopped["reason"] == "Dynamic ESS acquired control"
        writes = [p for _, p in traffic(gx) if p.startswith("W/")]
        await action(hass, "start_recording")
        assert await hass.config_entries.async_reload(entry.entry_id)
        assert (await action(hass, "recording_status"))["active"]
        restored = await status(hass)
        assert restored["mode"] == "off" and restored["reason"] == stopped["reason"]
        assert restored["last_watchdog"] == stopped["last_watchdog"]
        await eventually(lambda: hass.states.is_state("sensor.victron_charge_control_blocked_charging_hours", "23"))
        assert [p for _, p in traffic(gx) if p.startswith("W/")] == writes


async def test_expiry_runs_without_an_open_dashboard(controller_hass, gx, monkeypatch):
    hass = controller_hass
    async with bound_entry(hass, gx):
        await action(hass, "start_recording")
        saved = await action(hass, "stop_recording")
        now = hass.loop.time
        later = datetime.fromisoformat(saved["started_at"]) + timedelta(days=8)
        with patch("homeassistant.util.dt.utcnow", return_value=later):
            monkeypatch.setattr(hass.loop, "time", lambda: now() + 8 * 86400)
            for _ in range(50):
                await asyncio.sleep(.01)
                if (await action(hass, "recording_status"))["recording_count"] == 0:
                    break
            assert (await action(hass, "recording_status"))["recording_count"] == 0


async def test_space_cleanup_reclaims_legacy_pages_and_preserves_protected_data(
    controller_hass, gx, tmp_path,
):
    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        started = await action(hass, "start_recording")
        first = started["session_id"]
        await action(hass, "stop_recording")
        await manage(hass, "protect", first)
        second = (await action(hass, "start_recording"))["session_id"]
        await action(hass, "stop_recording")
        await hass.config_entries.async_unload(entry.entry_id)

        def legacy_database():
            # Reproduce the legacy database format and pad the second
            # recording beyond the requested 100 MB cap.
            path = next((tmp_path / f".{DOMAIN}").glob("*.sqlite"))
            with sqlite3.connect(path) as db:
                db.execute("PRAGMA auto_vacuum=NONE")
                db.execute("VACUUM")
                db.executemany("INSERT INTO evidence VALUES (?, ?, zeroblob(1000000))", (
                    (second, index) for index in range(1000, 1101)
                ))
            db.close()

        await asyncio.to_thread(legacy_database)
        assert await hass.config_entries.async_setup(entry.entry_id)
        assert (await action(hass, "recording_status"))["storage_bytes"] > 100_000_000
        low = shutil.disk_usage(tmp_path)._replace(free=130_000_000)
        with patch("shutil.disk_usage", return_value=low):
            failed = await websocket(hass, action="configure", storage_limit_mb=100)
            assert failed["error"]["code"] == "recording_insufficient_space"
        assert await recording_rows(hass, first)
        result = (await websocket(hass, action="configure", storage_limit_mb=100))["result"]
        assert [item["session_id"] for item in result["recordings"]] == [first]
        assert result["status"]["storage_bytes"] <= 100_000_000
        assert await recording_rows(hass, first)


async def test_mid_capture_permission_failure_preserves_evidence(controller_hass, gx, notifications):
    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        started = await action(hass, "start_recording")
        with patch("shutil.disk_usage", side_effect=PermissionError("private-path")):
            for _ in range(100):
                await asyncio.sleep(.02)
                result = await action(hass, "recording_status")
                if not result["active"]:
                    break
        assert not result["active"] and result["unknown_loss"]
        assert result["last_error_code"] == "recording_storage_unavailable"
        assert result["dropped_samples"] >= 1
        assert notifications and "private-path" not in str(notifications)
        assert await recording_rows(hass, started["session_id"])
        assert (await action(hass, "recording_status"))["recording_count"] == 1
        assert await hass.config_entries.async_reload(entry.entry_id)
        assert not (await action(hass, "recording_status"))["active"]
        assert await recording_rows(hass, started["session_id"])


@pytest.mark.parametrize("damage", [
    "json_remove(summary, '$.deadline')",
    "json_remove(summary, '$.duration_seconds')",
    "json_set(summary, '$.duration_seconds', -1)",
    "json_set(summary, '$.duration_seconds', 'invalid')",
    "json_set(summary, '$.duration_seconds', 99999)",
    "json_remove(summary, '$.dropped_events')",
    "json_remove(summary, '$.size_bytes')",
    "json_remove(summary, '$.samples')",
    "json_remove(summary, '$.expected_samples')",
    "json_remove(summary, '$.started_at')",
    "json_remove(summary, '$.session_id')",
    "json_remove(summary, '$.total_rows')",
    "json_remove(summary, '$.reason')",
])
async def test_damaged_checkpoint_does_not_restart_or_block_controller(controller_hass, gx, tmp_path, damage):
    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        started = await action(hass, "start_recording")
        await hass.config_entries.async_unload(entry.entry_id)

        def damage_checkpoint():
            path = next((tmp_path / f".{DOMAIN}").glob("*.sqlite"))
            with sqlite3.connect(path) as db:
                db.execute(f"UPDATE sessions SET summary = {damage}")
            db.close()

        await asyncio.to_thread(damage_checkpoint)
        assert await hass.config_entries.async_setup(entry.entry_id)
        saved = await action(hass, "recording_status")
        assert not saved["active"] and saved["reason"] == "interrupted" and saved["unknown_loss"]
        assert await recording_rows(hass, started["session_id"])
        assert (await status(hass))["mode"] == "off"


async def test_corrupt_middle_block_preserves_readable_prefix(controller_hass, gx, tmp_path):
    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        await action(hass, "start_recording")
        for _ in range(70):
            await action(hass, "mark_event")
        saved = await action(hass, "stop_recording")
        await hass.config_entries.async_unload(entry.entry_id)

        def damage_middle():
            path = next((tmp_path / f".{DOMAIN}").glob("*.sqlite"))
            with sqlite3.connect(path) as db:
                db.execute("UPDATE evidence SET payload = x'789c' WHERE last_row = "
                           "(SELECT last_row FROM evidence ORDER BY last_row DESC LIMIT 1 OFFSET 1)")
            db.close()

        await asyncio.to_thread(damage_middle)
        assert await hass.config_entries.async_setup(entry.entry_id)
        partial = await action(hass, "recording_status")
        assert partial["reason"] == "interrupted" and partial["unknown_loss"]
        rows = await recording_rows(hass, saved["session_id"], limit=50)
        assert len(rows) == partial["total_rows"] < saved["total_rows"]
        assert rows[0]["kind"] == "baseline" and rows[-1]["kind"] == "marker"


@pytest.mark.parametrize("damage", [
    "UPDATE sessions SET summary = json_set(summary, '$.started_at', '2026-12-26T01:00:00')",
    "UPDATE sessions SET summary = json_remove(summary, '$.duration_seconds')",
    "UPDATE settings SET value = json_set(value, '$.ring_minutes', null)",
    "UPDATE settings SET value = json_set(value, '$.retention_days', 'bad', '$.profile', json('[]'), "
    "'$.duration_minutes', -1, '$.ring_enabled', 1, '$.recording_limit', 0)",
    "UPDATE settings SET value = '[]'",
])
async def test_malformed_catalog_never_blocks_setup(controller_hass, gx, tmp_path, damage):
    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        await websocket(hass, action="configure", ring_enabled=True)
        started = await action(hass, "start_recording")
        await action(hass, "stop_recording")
        await hass.config_entries.async_unload(entry.entry_id)

        def damage_checkpoint():
            path = next((tmp_path / f".{DOMAIN}").glob("*.sqlite"))
            with sqlite3.connect(path) as db:
                db.execute(damage)
            db.close()

        await asyncio.to_thread(damage_checkpoint)
        assert await hass.config_entries.async_setup(entry.entry_id)
        assert (await status(hass))["mode"] == "off"
        saved = await action(hass, "recording_status")
        assert not saved["active"]
        assert await recording_rows(hass, started["session_id"])
        if damage.startswith("UPDATE sessions"):
            assert saved["reason"] == "interrupted" and saved["unknown_loss"]
        else:
            assert not saved["ring_enabled"] and saved["ring_minutes"] == 15
            assert saved["recording_limit"] == 20 and saved["retention_days"] == 7
            restarted = await action(hass, "start_recording")
            assert restarted["profile"] == "high_detail" and restarted["duration_minutes"] == 60
