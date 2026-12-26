"""Automatic recordings through HA and the isolated GX simulator."""

import asyncio
from datetime import datetime, timedelta
import json
import shutil
import sqlite3
from threading import Event
from unittest.mock import patch

import pytest

from .test_gx_actions import OPTIMIZED, bound_entry, notifications as notifications, set_mode
from .test_gx_flow import controller_hass as controller_hass, gx as gx
from .test_gx_replay import start, switch, writes as writes
from .test_gx_stop_rehearsal import wait_for_status
from .test_recent_history import marker_api as marker_api
from .test_recording import action, recording_rows, websocket
from .test_recording_entities import ACTIVE, COUNT, REMAINING, enable_entities

pytestmark = pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)


async def configure(hass, **options):
    result = await websocket(hass, action="configure", **options)
    assert result["success"], result
    return result["result"]["settings"]


async def test_shared_opt_in_requires_sufficient_ring_or_zero_history(controller_hass, gx):
    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        initial = (await websocket(hass))["result"]["settings"]
        assert not initial["automatic_enabled"]
        assert initial["before_minutes"] == initial["cooldown_minutes"] == 15
        assert initial["after_minutes"] == 5
        assert {k for k, v in initial.items() if k.startswith("trigger_") and v} == {
            "trigger_watchdog", "trigger_disconnect", "trigger_conflict", "trigger_verification",
            "trigger_required_sensor",
        }
        assert {k for k, v in initial.items() if k.startswith("trigger_") and not v} == {
            "trigger_action_changes", "trigger_oscillation", "trigger_feedback", "trigger_import_excess",
        }
        for options in ({}, {"ring_enabled": True, "ring_minutes": 5}):
            error = await websocket(hass, action="configure", automatic_enabled=True, **options)
            assert error["error"]["code"] == "recording_ring_required"
        settings = await configure(hass, automatic_enabled=True, before_minutes=0, after_minutes=0)
        assert not settings["ring_enabled"]
        saved = await configure(hass, ring_enabled=True, before_minutes=60, ring_minutes=60,
                                after_minutes=30, trigger_conflict=False, cooldown_minutes=1)
        for options in ({"ring_enabled": False}, {"before_minutes": 61}, {"after_minutes": 31},
                        {"cooldown_minutes": 0}, {"before_minutes": -1}, {"trigger_disconnect": 1}):
            assert not (await websocket(hass, action="configure", **options))["success"]
        assert await hass.config_entries.async_reload(entry.entry_id)
        assert (await websocket(hass))["result"]["settings"] == saved


async def saved(hass, count=1):
    async with asyncio.timeout(3):
        while True:
            sessions = (await websocket(hass))["result"]["recordings"]
            if len(sessions) >= count:
                return sessions[0]
            await asyncio.sleep(.02)


async def test_zero_windows_capture_sensor_loss_only_after_arming(controller_hass, gx, notifications, writes):
    hass = controller_hass
    async with bound_entry(hass, gx):
        for options in ({"automatic_enabled": False}, {"automatic_enabled": True, "trigger_required_sensor": False}):
            await configure(hass, before_minutes=0, after_minutes=0, **options)
            await gx.control(lost_soc=True)
            await wait_for_status(hass, lambda s: "soc" in s["required_unavailable"])
            await gx.control(lost_soc=False)
            await wait_for_status(hass, lambda s: not s["required_unavailable"])
            assert (await action(hass, "recording_status"))["recording_count"] == 0
        await configure(hass, trigger_required_sensor=True)
        await gx.control(lost_soc=True)
        await wait_for_status(hass, lambda s: "soc" in s["required_unavailable"])
        result = await saved(hass)
        assert result["samples"] == result["duration_seconds"] == 0
        assert result["reason"] == "completed" and not writes
        rows = await recording_rows(hass, result["session_id"])
        assert any(row["kind"] == "safety" and row["data"]["required_unavailable"] == ["soc"] for row in rows)
        [marker] = [row["data"] for row in rows if row["kind"] == "incident"]
        assert marker["fault"] == "required_sensor" and marker["phase"] == "trigger"
        assert marker["version"] == 1
        assert "incidents" not in await action(hass, "recording_status")
        [notice] = [item for item in notifications.values() if "Diagnostics" in item["message"]]
        assert result["session_id"] not in str(notice) and gx.password not in str(notice)


@pytest.mark.parametrize("after_minutes", [1, 30])
async def test_manual_overlap_merges_once_and_keeps_later_deadline(controller_hass, gx, after_minutes, notifications):
    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        await configure(hass, automatic_enabled=True, ring_enabled=True, after_minutes=after_minutes)
        await action(hass, "mark_event", comment="earlier")
        await asyncio.sleep(1.05)
        started = await action(hass, "start_recording", duration_minutes=15, profile="standard")
        await action(hass, "mark_event", comment="inside")
        await gx.control(lost_soc=True)
        await wait_for_status(hass, lambda s: "soc" in s["required_unavailable"])
        await hass.async_block_till_done()
        state = (await websocket(hass))["result"]["status"]
        assert state["active"] and state["session_id"] == started["session_id"]
        [incident] = state["incidents"]
        assert incident["fault"] == "required_sensor"
        assert 1 <= incident["before_seconds"] < 10
        assert incident["requested_before_seconds"] == 900
        assert max(900, after_minutes * 60) - 5 <= state["remaining_seconds"] <= max(900, after_minutes * 60)
        assert not any("Diagnostics" in n["message"] for n in notifications.values())
        await action(hass, "stop_recording")
        assert await hass.config_entries.async_reload(entry.entry_id)
        result = await saved(hass)
        assert result["reason"] == "stopped" and result["early_stop"]
        assert result["history_samples"] == result["samples"] == result["expected_samples"] == 1
        rows = await recording_rows(hass, started["session_id"])
        assert [row["sequence"] for row in rows] == list(range(len(rows)))
        assert [row["elapsed_seconds"] for row in rows] == sorted(row["elapsed_seconds"] for row in rows)
        assert len([r for r in rows if r["kind"] == "marker" and r["has_note"]]) == 2
        assert len([r for r in rows if r["kind"] == "baseline"]) == 1
        assert [r["data"]["phase"] for r in rows if r["kind"] == "incident"] == ["trigger", "early_stop"]
        assert len([n for n in notifications.values() if "Diagnostics" in n["message"]]) == 1


async def test_reconnect_loop_uses_original_cooldown_and_separates_new_fault(
    controller_hass, gx, notifications, monkeypatch,
):
    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        await configure(hass, automatic_enabled=True, before_minutes=0, after_minutes=0, cooldown_minutes=1)
        clock = hass.loop.time
        jump = 0
        monkeypatch.setattr(hass.loop, "time", lambda: clock() + jump)

        async def outage(active):
            await gx.control(mqtt_outage=active)
            await wait_for_status(hass, lambda s: s["connected"] != active)
            await hass.async_block_till_done()

        await outage(True)
        first = await saved(hass)
        await outage(False)
        jump = 30
        await outage(True)
        await outage(False)
        rows = await recording_rows(hass, first["session_id"])
        events = [row["data"] for row in rows if row["kind"] == "incident"]
        assert [e["phase"] for e in events] == ["trigger", "recovered", "repeat", "recovered"]
        assert {e["incident_id"] for e in events} == {events[0]["incident_id"]}
        assert all(e["fault"] == "disconnect" for e in events)
        assert [r["data"]["reason"] for r in rows if r["kind"] == "gap"] == ["cooldown"] * 3
        assert (await action(hass, "recording_status"))["recording_count"] == 1
        await gx.control(lost_soc=True)
        second = await saved(hass, 2)
        assert second["incidents"][0]["fault"] == "required_sensor"
        await gx.control(lost_soc=False)
        await wait_for_status(hass, lambda s: not s["required_unavailable"])
        jump = 61
        await outage(True)
        third = await saved(hass, 3)
        assert third["incidents"][0]["fault"] == "disconnect"
        await outage(False)
        assert await hass.config_entries.async_reload(entry.entry_id)
        await outage(True)
        assert (await action(hass, "recording_status"))["recording_count"] == 3
        assert len([n for n in notifications.values() if "Diagnostics" in n["message"]]) == 3


@pytest.mark.parametrize("manual", [False, True])
async def test_restart_marks_automatic_gap_and_only_resumes_manual_deadline(controller_hass, gx, manual, notifications):
    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        await configure(hass, automatic_enabled=True, ring_enabled=True, after_minutes=30)
        if manual:
            original = await action(hass, "start_recording", duration_minutes=15)
        await set_mode(hass, "force_charge")
        await wait_for_status(hass, lambda s: s["observed"]["ram"] == 3000)
        await gx.control(lost_soc=True)
        stopped = await wait_for_status(hass, lambda s: s["latched"])
        await gx.control(lost_soc=False)
        await wait_for_status(hass, lambda s: not s["required_unavailable"] and not s["cleanup"])
        before = (await websocket(hass))["result"]["status"]
        assert before["active"] and before["remaining_seconds"] > 1700
        assert {"watchdog", "required_sensor"} <= {e["fault"] for e in before["incidents"]}
        assert await hass.config_entries.async_reload(entry.entry_id)
        restored = await action(hass, "recording_status")
        assert restored["active"] == manual
        assert restored["unknown_loss"]
        if manual:
            assert restored["deadline"] == original["deadline"]
            await action(hass, "stop_recording")
        else:
            assert restored["reason"] == "interrupted"
        rows = await recording_rows(hass, before["session_id"])
        assert any(row["kind"] == "gap" and row["data"]["reason"] == "restart" for row in rows)
        assert len([n for n in notifications.values() if "Diagnostics" in n["message"]]) == 1
        await wait_for_status(hass, lambda s: s["latched"] and s["mode"] == "off" and s["reason"] == stopped["reason"])


@pytest.mark.parametrize("history", [False, True])
async def test_second_failed_verification_groups_with_watchdog(
    controller_hass, gx, notifications, writes, marker_api, history,
):
    from .test_recording_export import download

    hass = controller_hass
    async with bound_entry(hass, gx):
        await set_mode(hass, "manual")
        await wait_for_status(hass, lambda s: s["observed"]["ram"] == 0)
        await configure(hass, automatic_enabled=True, ring_enabled=history, before_minutes=5 if history else 0,
                        after_minutes=0)
        await gx.control(write_mode="reject")
        await set_mode(hass, "force_charge")
        await wait_for_status(hass, lambda s: s["commands"]["ram"]["state"] == "mismatch")
        assert (await action(hass, "recording_status"))["recording_count"] == 0
        await gx.control(write_mode="timeout")
        stopped = await wait_for_status(hass, lambda s: s["latched"])
        await gx.control(write_mode="normal")
        assert stopped["reason"] == "Two consecutive RAM verification failures"
        assert [w for _, w in writes].count(3000) == 2
        session = await saved(hass)
        assert {e["fault"] for e in session["incidents"]} == {"verification", "watchdog"}
        files = await download(marker_api, session)
        diagnostics = json.loads(files["diagnostics.json"])
        assert diagnostics["status"]["latched"] and diagnostics["last_watchdog"]
        commands = [json.loads(row) for row in files["commands.jsonl"].splitlines()]
        [timeout] = [row for row in commands if row["data"]["transition"] == "timeout"]
        verification, watchdog = session["incidents"]
        assert timeout["timestamp"] == verification["timestamp"] < watchdog["timestamp"]
        assert diagnostics["last_watchdog"]["timestamp"] == watchdog["timestamp"]
        assert not timeout["context"] and not diagnostics["last_watchdog"]["context"]
        assert len([n for n in notifications.values() if "Diagnostics" in n["message"]]) == 1


async def test_conflict_repeats_keep_deadline_distinct_fault_extends_with_limit(
    controller_hass, gx, monkeypatch, notifications,
):
    hass = controller_hass
    async with bound_entry(hass, gx):
        await configure(hass, automatic_enabled=True, before_minutes=0, after_minutes=30)
        clock = hass.loop.time
        jump = 0
        monkeypatch.setattr(hass.loop, "time", lambda: clock() + jump)

        async def conflict(active):
            await gx.control(dess=active)
            await wait_for_status(hass, lambda s: bool(s["conflicts"]) == active)
            await hass.async_block_till_done()

        await conflict(True)
        first = await action(hass, "recording_status")
        assert first["active"]
        await conflict(False)
        jump = 120
        await conflict(True)
        assert (await action(hass, "recording_status"))["deadline"] == first["deadline"]
        await conflict(False)
        jump = 1200
        await gx.control(lost_soc=True)
        await wait_for_status(hass, lambda s: "soc" in s["required_unavailable"])
        await hass.async_block_till_done()
        assert (await action(hass, "recording_status"))["remaining_seconds"] > 1790
        jump = 2400
        await conflict(True)
        assert (await action(hass, "recording_status"))["remaining_seconds"] <= 1200
        jump = 3601
        completed = await saved(hass)
        assert completed["session_id"] == first["session_id"]
        assert completed["duration_seconds"] == 3600 and completed["coverage_limited"]
        assert [i["phase"] for i in completed["incidents"]][:3] == ["trigger", "recovered", "repeat"]
        assert len([n for n in notifications.values() if "Diagnostics" in n["message"]]) == 1


@pytest.mark.parametrize("fault", ["action_changes", "oscillation"])
async def test_six_changes_required_excluding_off_and_ordinary_soc_cutoff(controller_hass, gx, fault):
    hass = controller_hass
    async with bound_entry(hass, gx):
        await configure(hass, automatic_enabled=True, before_minutes=0, after_minutes=0, **{"trigger_" + fault: True})
        await set_mode(hass, "force_charge")
        await wait_for_status(hass, lambda s: s["observed"]["ram"] == 3000)
        await gx.control(soc=95)
        await wait_for_status(hass, lambda s: s["observed"]["ram"] == 0)
        await set_mode(hass, "off")
        await wait_for_status(hass, lambda s: not s["cleanup"])
        await gx.control(soc=65)
        await wait_for_status(hass, lambda s: s["measured"]["soc"] == 65)
        await set_mode(hass, "force_charge")
        await wait_for_status(hass, lambda s: s["observed"]["ram"] == 3000)
        for index in range(6):
            if fault == "oscillation":
                power = 3500 if index % 2 == 0 else 3000
                await hass.services.async_call("number", "set_value", {
                    "entity_id": "number.victron_charge_control_charge_power", "value": power,
                }, blocking=True)
            else:
                power = 0 if index % 2 == 0 else 3000
                await set_mode(hass, "force_charge" if power else "manual")
            await wait_for_status(hass, lambda s: s["observed"]["ram"] == power)
            if index < 5:
                assert (await action(hass, "recording_status"))["recording_count"] == 0
        session = await saved(hass)
        assert [e["fault"] for e in session["incidents"]] == [fault]


async def test_three_distinct_meter_reports_over_ten_seconds_leave_import_pause_intact(controller_hass, gx, monkeypatch):
    hass = controller_hass
    meter = "sensor.local_power"
    unit = {"unit_of_measurement": "W"}
    hass.states.async_set(meter, "0", unit)
    await start(hass, gx, grid_power_entity=meter)
    await switch(hass, "measured_grid_import_limit", True)
    await configure(hass, automatic_enabled=True, before_minutes=0, after_minutes=0, trigger_import_excess=True)
    await set_mode(hass, "force_charge")
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == 3000)
    clock = hass.loop.time
    jump = 0
    monkeypatch.setattr(hass.loop, "time", lambda: clock() + jump)
    for jump, value in [(0, "5249"), (5, "5250"), (10, "5251"), (11, "unavailable"),
                        (12, "5250"), (16, "5250"), (20, "5250")]:
        hass.states.async_set(meter, value, unit)
        await hass.async_block_till_done()
        assert (await action(hass, "recording_status"))["recording_count"] == 0
    jump = 22
    hass.states.async_set(meter, "5250", unit)
    result = await saved(hass)
    assert result["incidents"][0]["fault"] == "import_excess"
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == 0 and not s["latched"])


async def test_feedback_requires_thirty_seconds_in_fallback(controller_hass, gx, monkeypatch):
    hass = controller_hass
    meter = "sensor.local_power"
    hass.states.async_set(meter, "unavailable", {"unit_of_measurement": "W"})
    await start(hass, gx, grid_power_entity=meter)
    await switch(hass, "battery_power_control", True)
    await configure(hass, automatic_enabled=True, before_minutes=0, after_minutes=0, trigger_feedback=True)
    clock = hass.loop.time
    jump = 0
    monkeypatch.setattr(hass.loop, "time", lambda: clock() + jump)
    await set_mode(hass, "force_charge")
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == 3000)
    for jump, power in [(27, 2900), (30, 3000)]:
        await hass.services.async_call("number", "set_value", {
            "entity_id": "number.victron_charge_control_charge_power", "value": power,
        }, blocking=True)
        await wait_for_status(hass, lambda s: s["observed"]["ram"] == power)
        if jump == 27:
            assert (await action(hass, "recording_status"))["recording_count"] == 0
    result = await saved(hass)
    assert result["incidents"][0]["fault"] == "feedback"


async def test_arming_without_a_ring_cannot_store_a_private_note(controller_hass, gx):
    hass = controller_hass
    async with bound_entry(hass, gx):
        await configure(hass, automatic_enabled=True, before_minutes=0)
        assert (await websocket(hass, action="mark"))["error"]["code"] == "marker_inactive"
        await configure(hass, automatic_enabled=False)
        await gx.control(lost_soc=True)
        await wait_for_status(hass, lambda s: "soc" in s["required_unavailable"])
        assert not (await action(hass, "recording_status"))["active"]


async def test_cooldown_history_bounded_and_protected_limit_blocks_new_incidents(controller_hass, gx, notifications):
    hass = controller_hass
    async with bound_entry(hass, gx):
        await configure(hass, automatic_enabled=True, before_minutes=0, after_minutes=0, recording_limit=1)
        for index in range(66):
            active = index % 2 == 0
            await gx.control(dess=active)
            await wait_for_status(hass, lambda s: bool(s["conflicts"]) == active)
            await hass.async_block_till_done()
        first = await saved(hass)
        assert len(first["incidents"]) == 64 and first["timeline_limited"] and first["unknown_loss"]
        rows = await recording_rows(hass, first["session_id"])
        assert len([r for r in rows if r["kind"] == "incident"]) == 64
        await websocket(hass, "recording_manage", action="protect", session_id=first["session_id"])
        await configure(hass, after_minutes=1)
        await gx.control(lost_soc=True)
        await wait_for_status(hass, lambda s: "soc" in s["required_unavailable"])
        await hass.async_block_till_done()
        status = await action(hass, "recording_status")
        assert not status["active"] and status["recording_count"] == 1
        assert status["last_error_code"] == "recording_protected_limit"
        assert len([n for n in notifications.values() if "Diagnostics" in n["message"]]) == 1


async def test_entities_follow_automatic_session(controller_hass, gx):
    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        await enable_entities(hass, entry)
        await configure(hass, automatic_enabled=True, before_minutes=0)
        await gx.control(lost_soc=True)
        await wait_for_status(hass, lambda s: "soc" in s["required_unavailable"])
        await hass.async_block_till_done()
        assert hass.states.is_state(ACTIVE, "on")
        assert hass.states.is_state(REMAINING, "300")
        await action(hass, "stop_recording")
        assert hass.states.is_state(ACTIVE, "off") and hass.states.is_state(COUNT, "1")


@pytest.mark.parametrize("field,damage", [
    ("$.incidents[0].timestamp", "broken"), ("$.incidents[0].fault", "unknown"),
    ("$.manual_deadline", "2020-01-01T10:00:00+00:00"), ("$.history_expected_samples", "broken"),
])
async def test_damaged_incident_metadata_cannot_restart_a_timer(controller_hass, gx, tmp_path, field, damage):
    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        await configure(hass, automatic_enabled=True, ring_enabled=True, after_minutes=30)
        started = await action(hass, "start_recording", duration_minutes=15)
        await gx.control(lost_soc=True)
        await wait_for_status(hass, lambda s: "soc" in s["required_unavailable"])
        await hass.async_block_till_done()
        await hass.config_entries.async_unload(entry.entry_id)

        def damage_media():
            path = next((tmp_path / ".victron_charge_control").glob("*.sqlite"))
            with sqlite3.connect(path) as db:
                db.execute("UPDATE sessions SET summary = json_set(summary, ?, ?)", (field, damage))
            db.close()

        await asyncio.to_thread(damage_media)
        assert await hass.config_entries.async_setup(entry.entry_id)
        restored = await action(hass, "recording_status")
        assert restored["reason"] == "interrupted" and restored["unknown_loss"]
        assert not restored["active"] and await recording_rows(hass, started["session_id"])


async def test_slow_save_cannot_move_the_first_occurrence_or_restart_cooldown(controller_hass, gx, monkeypatch):
    hass = controller_hass
    async with bound_entry(hass, gx):
        await configure(hass, ring_enabled=True, automatic_enabled=True, cooldown_minutes=1, after_minutes=0)
        clock, jump = hass.loop.time, 0
        monkeypatch.setattr(hass.loop, "time", lambda: clock() + jump)
        started, resume = Event(), Event()
        disk_usage = shutil.disk_usage

        def slow_disk(path):
            started.set()
            resume.wait(5)
            return disk_usage(path)

        monkeypatch.setattr(shutil, "disk_usage", slow_disk)
        saving = asyncio.create_task(action(hass, "save_ring_buffer"))
        try:
            assert await asyncio.to_thread(started.wait, 2)
            for active in (True, False, True):
                if not active:
                    jump = 61
                await gx.control(dess=active)
                await wait_for_status(hass, lambda s: bool(s["conflicts"]) == active)
        finally:
            resume.set()
            await saving
        await hass.async_block_till_done()
        sessions = (await websocket(hass))["result"]["recordings"]
        assert len(sessions) == 3  # Ring save and two incidents over a minute apart.
        for session in sessions[:2]:
            assert session["incidents"][0]["phase"] == "trigger"


async def test_restart_after_auto_deadline_excludes_downtime_from_sampled_coverage(controller_hass, gx):
    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        await configure(hass, automatic_enabled=True, before_minutes=0)
        await gx.control(lost_soc=True)
        await wait_for_status(hass, lambda s: "soc" in s["required_unavailable"])
        await hass.async_block_till_done()
        started = await action(hass, "recording_status")
        await hass.config_entries.async_unload(entry.entry_id)
        later = datetime.fromisoformat(started["deadline"]) + timedelta(seconds=60)
        with patch("homeassistant.util.dt.utcnow", return_value=later):
            assert await hass.config_entries.async_setup(entry.entry_id)
            session = await saved(hass)
            assert session["reason"] == "interrupted" and session["duration_seconds"] == 300
            assert session["sampling_seconds"] < 10
            assert session["expected_samples"] == 300 and session["unknown_loss"]


async def test_live_gap_moves_with_its_sample_when_history_is_prepended(controller_hass, gx, monkeypatch):
    hass = controller_hass
    async with bound_entry(hass, gx):
        clock, jump = hass.loop.time, 0
        monkeypatch.setattr(hass.loop, "time", lambda: clock() + jump)
        await configure(hass, ring_enabled=True, automatic_enabled=True, after_minutes=0)
        jump = 4
        await asyncio.sleep(.05)
        started = await action(hass, "start_recording", profile="standard")
        jump = 20
        await asyncio.sleep(.05)
        await gx.control(lost_soc=True)
        await wait_for_status(hass, lambda s: "soc" in s["required_unavailable"])
        await gx.control(lost_soc=False)
        await wait_for_status(hass, lambda s: not s["required_unavailable"])
        await hass.async_block_till_done()
        result = await action(hass, "stop_recording")
        assert "early_stop" not in result and result["expected_samples"] == 7
        rows = await recording_rows(hass, started["session_id"])
        [history, live] = [row["data"] for row in rows if row["kind"] == "gap"]
        assert history["dropped_samples"] == 3 and live["dropped_samples"] == 2
        assert live["from_seconds"] == pytest.approx(9, abs=.5)
        assert live["to_seconds"] == pytest.approx(14, abs=.5)


async def test_rejected_capture_retries_during_original_cooldown(controller_hass, gx, notifications, monkeypatch):
    hass = controller_hass
    async with bound_entry(hass, gx):
        await action(hass, "start_recording")
        manual = await action(hass, "stop_recording")
        await websocket(hass, "recording_manage", action="protect", session_id=manual["session_id"])
        await configure(hass, automatic_enabled=True, before_minutes=0, after_minutes=0,
                        cooldown_minutes=1, recording_limit=1)
        clock, jump = hass.loop.time, 0
        monkeypatch.setattr(hass.loop, "time", lambda: clock() + jump)

        async def sensor_loss(active):
            await gx.control(lost_soc=active)
            await wait_for_status(hass, lambda s: ("soc" in s["required_unavailable"]) == active)
            await hass.async_block_till_done()

        await sensor_loss(True)
        assert (await action(hass, "recording_status"))["last_error_code"] == "recording_protected_limit"
        await configure(hass, recording_limit=3)
        await sensor_loss(False)
        jump = 30
        await sensor_loss(True)
        status = await action(hass, "recording_status")
        assert status["recording_count"] == 2 and not status["last_error_code"]
        await sensor_loss(False)
        await sensor_loss(True)
        await sensor_loss(False)
        rows = await recording_rows(hass, status["session_id"])
        assert [row["data"]["phase"] for row in rows if row["kind"] == "incident"] == [
            "trigger", "recovered", "repeat", "recovered",
        ]
        jump = 61
        await sensor_loss(True)
        assert (await action(hass, "recording_status"))["recording_count"] == 3
        assert len([n for n in notifications.values() if "Diagnostics" in n["message"]]) == 2


async def test_two_required_losses_share_one_trigger_in_a_burst(controller_hass, gx, monkeypatch, notifications):
    from dev.gx.tests.test_protocol import CGWACS, SOC, connection

    hass = controller_hass
    async with bound_entry(hass, gx), connection(gx, "sensor-loss") as client:
        await configure(hass, ring_enabled=True, automatic_enabled=True, cooldown_minutes=1, after_minutes=1)
        started, resume = Event(), Event()
        disk_usage = shutil.disk_usage

        def slow_disk(path):
            started.set()
            resume.wait(5)
            return disk_usage(path)

        monkeypatch.setattr(shutil, "disk_usage", slow_disk)
        saving = asyncio.create_task(action(hass, "save_ring_buffer"))
        try:
            assert await asyncio.to_thread(started.wait, 2)
            for path in (SOC, f"{CGWACS}/AcPowerSetPoint"):
                client.publish(f"N/aabbccddeeff/{path}", b"")
            await wait_for_status(hass, lambda s: set(s["required_unavailable"]) == {"soc", "permanent"})
        finally:
            resume.set()
            await saving
        await hass.async_block_till_done()
        status = (await websocket(hass))["result"]["status"]
        trigger, repeat = status["incidents"]
        assert [trigger["phase"], repeat["phase"]] == ["trigger", "repeat"]
        assert repeat["incident_id"] == trigger["incident_id"]
        start = datetime.fromisoformat(trigger["timestamp"])
        assert datetime.fromisoformat(status["deadline"]) == start + timedelta(minutes=1)
        session = await action(hass, "stop_recording")
        rows = await recording_rows(hass, session["session_id"])
        losses = [row for row in rows if row["kind"] == "safety" and row["data"]["required_unavailable"]]
        assert [row["timestamp"] for row in losses] == [trigger["timestamp"], repeat["timestamp"]]
