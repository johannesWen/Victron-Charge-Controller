"""Investigate recorded evidence through administrator WebSocket commands."""

import asyncio
from datetime import datetime, timedelta
from itertools import batched

import pytest
from homeassistant.util import dt as dt_util

from dev.gx.tests.test_protocol import RAM, connection, eventually, traffic

from .test_gx_actions import OPTIMIZED, set_mode
from .test_gx_flow import controller_hass as controller_hass, gx as gx
from .test_gx_replay import ACTION, slot_hour as slot_hour
from .test_gx_stop_rehearsal import wait_for_status
from .test_measurements import setup
from .test_recording import action, recording_rows, websocket

pytestmark = pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)


async def test_chart_aligns_live_changes_decisions_and_actual_gx_targets(controller_hass, gx):
    hass = controller_hass
    hass.states.async_set("sensor.surplus", "1500", {"unit_of_measurement": "W"})
    await setup(hass, gx, solar_surplus_entity="sensor.surplus")
    await action(hass, "start_recording", profile="long_term")
    await set_mode(hass, "force_discharge")
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == -4500)
    await action(hass, "mark_event", comment="private note")
    session = await action(hass, "stop_recording")
    before = list(traffic(gx))
    response = await websocket(hass, "recording_chart", session_id=session["session_id"])
    assert response["success"]
    chart = response["result"]
    assert chart["start"] == session["started_at"] and chart["time_zone"] == "UTC"
    for role, value in {
        "grid_power": 300, "battery_power": 0, "soc": 65, "solar_surplus": 1500,
        "max_soc": 95, "buy_price": .05, "mode": "force_discharge", "desired_action": "discharge",
        "target_setpoint": -4500, "sent": -4500, "observed": -4500, "dispatch": "discharge",
    }.items():
        assert chart["series"][role][-1][1] == value, role
    assert {m["kind"] for m in chart["markers"]} >= {"note", "change"}
    assert "private" not in str(chart)
    assert list(traffic(gx)) == before


async def test_point_resolves_command_and_its_original_decision_context(controller_hass, gx):
    hass = controller_hass
    await setup(hass, gx)
    await action(hass, "start_recording")
    await set_mode(hass, "force_charge")
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == 3000)
    await action(hass, "mark_event", comment="private note")
    session = await action(hass, "stop_recording")
    before = list(traffic(gx))
    options = {"session_id": session["session_id"]}
    chart = (await websocket(hass, "recording_chart", **options))["result"]
    note = next(m for m in chart["markers"] if m["kind"] == "note")
    point = (await websocket(hass, "recording_point", at=note["timestamp"], **options))["result"]
    assert point["row"]["has_note"] and point["row"]["sequence"] == note["sequence"]
    assert point["previous"] == note["sequence"] - 1 and point["next"] is None
    assert point["decision"]["timestamp"] < point["row"]["timestamp"]
    assert point["settings"]["data"]["revision"] == point["decision"]["data"]["revision"]
    assert point["settings"]["data"]["values"]["charge_power"] == 3000
    assert "private" not in str(point)
    sent = chart["series"]["sent"][-1]
    command = (await websocket(hass, "recording_point", at=sent[0], **options))["result"]
    assert command["row"]["kind"] == "command"
    assert command["row"]["data"]["decision_id"] == command["decision"]["data"]["decision_id"]
    assert command["decision"]["data"]["calculation"]["setting_w"] == 3000
    assert any(r["data"]["role"] == "ram" and r["data"]["transition"] == "confirmed"
               and r["data"]["delay_seconds"] > 0 for r in command["commands"])
    selected = await websocket(hass, "recording_point", sequence=command["decision"]["sequence"], **options)
    assert selected["result"]["commands"] == command["commands"]
    assert command["commands_truncated"] is False
    assert list(traffic(gx)) == before


async def test_window_restricts_navigation_and_commands_but_preserves_prior_context(controller_hass, gx):
    hass = controller_hass
    owner = await hass.auth.async_create_user("Operator")
    viewer = await hass.auth.async_create_user("Viewer")
    await setup(hass, gx)
    await action(hass, "start_recording")
    await set_mode(hass, "force_charge")
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == 3000)
    await action(hass, "mark_event")
    await action(hass, "mark_event", comment="unrelated note")
    session = await action(hass, "stop_recording")
    session_id = session["session_id"]
    chart = (await websocket(hass, "recording_chart", session_id=session_id))["result"]
    marker = next(m for m in chart["markers"] if m["kind"] == "marker")
    stamp = marker["timestamp"]
    bounds = {"session_id": session_id, "start": stamp, "end": stamp}
    window = (await websocket(hass, "recording_chart", **bounds))["result"]
    assert window["markers"] == [marker] and not window["findings"]
    point = (await websocket(hass, "recording_point", sequence=marker["sequence"], **bounds))["result"]
    assert point["next"] is point["previous"] is None and not point["commands"]
    assert point["decision"]["context"] and point["decision"]["timestamp"] < stamp
    assert point["settings"]["context"] and "changes" not in point["settings"]["data"]
    assert point["settings"]["data"]["values"]["control_mode"] == "force_charge"
    for extra in ({}, {"at": stamp, "sequence": 0}, {"at": chart["start"]}, {"sequence": 0}, {"sequence": True}):
        assert not (await websocket(hass, "recording_point", **bounds, **extra))["success"]
    owner.is_active = False
    for cmd, extra in (("recording_chart", {}), ("recording_point", {"at": stamp})):
        for user in owner, viewer:
            denied = await websocket(hass, cmd, user=user, **bounds, **extra)
            assert denied["error"]["code"] == "unauthorized"
        for invalid in (
            {"end": "2025-01-01T10:00:00"}, {"start": "bad"}, {"start": chart["end"], "end": stamp},
            {"session_id": "0" * 32}, {"include_notes": True},
        ):
            assert not (await websocket(hass, cmd, **(bounds | invalid), **extra))["success"]


async def test_large_capture_keeps_extrema_marker_counts_and_unplotted_originals(controller_hass, gx, monkeypatch):
    hass = controller_hass
    meter = "sensor.test_meter"
    watts = {"unit_of_measurement": "W"}
    hass.states.async_set(meter, "0", watts)
    await setup(hass, gx, "external", grid_power_entity=meter)
    clock, utc, jump = hass.loop.time, dt_util.utcnow, 0
    monkeypatch.setattr(hass.loop, "time", lambda: clock() + jump)
    monkeypatch.setattr(dt_util, "utcnow", lambda: utc() + timedelta(seconds=jump))
    await action(hass, "start_recording", duration_minutes=1440, profile="long_term")
    # Force many reports into one chart bucket followed by a quiet interval.
    for index in range(1600):
        value = {754: -20000, 755: 23000, 756: "unavailable"}.get(index, index)
        hass.states.async_set(meter, str(value), watts)
        if index % 20 == 0:
            await action(hass, "mark_event", comment="private note")
        if index % 40 == 39:
            await hass.async_block_till_done()
    jump = 7200
    await asyncio.sleep(.05)
    session = await action(hass, "stop_recording")
    assert session["dropped_events"] == 0
    options = {"session_id": session["session_id"]}
    chart = (await websocket(hass, "recording_chart", **options))["result"]
    values = [value for _, value in chart["series"]["grid_power"]]
    assert len(values) <= 1024
    assert -20000 in values and 23000 in values and None in values
    notes = [m for m in chart["markers"] if m["kind"] == "note"]
    assert len(notes) == 1 and notes[0]["count"] == 80
    assert "private" not in str(chart)
    # Navigate to the raw transition immediately after the maximum.
    stamp = next(t for t, v in chart["series"]["grid_power"] if v == 23000)
    peak = (await websocket(hass, "recording_point", at=stamp, **options))["result"]
    assert peak["row"]["data"]["grid_power"]["value"] == 23000
    missing = (await websocket(hass, "recording_point", sequence=peak["next"], **options))["result"]
    assert missing["row"]["data"]["grid_power"]["state"] == "unavailable"
    assert missing["previous"] == peak["row"]["sequence"]
    # A zoom must recover every transition in this dense burst.
    zoom = {**options, "start": stamp, "end": missing["row"]["timestamp"]}
    window = (await websocket(hass, "recording_chart", **zoom))["result"]
    assert [v for _, v in window["series"]["grid_power"]] == [23000, None]
    last = (await websocket(hass, "recording_point", at=zoom["end"], **zoom))["result"]
    assert last["row"] == missing["row"] and last["next"] is None
    # Another card's zoom cannot change or truncate a direct request.
    original = (await websocket(hass, "recording_point", at=stamp, **options))["result"]
    assert original == peak


async def test_point_cannot_invent_a_future_decision(controller_hass, gx):
    hass = controller_hass
    await setup(hass, gx)
    await action(hass, "start_recording")
    await set_mode(hass, "force_charge")
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == 3000)
    saved = await action(hass, "stop_recording")
    options = {"session_id": saved["session_id"]}
    baseline = (await websocket(hass, "recording_point", sequence=0, **options))["result"]
    assert baseline["row"]["kind"] == "baseline"
    assert baseline["previous"] is baseline["decision"] is baseline["settings"] is None
    assert baseline["next"] == 1 and not baseline["commands"]


async def test_chart_gaps_break_signals_and_link_to_the_clipped_finding(controller_hass, gx, monkeypatch):
    hass = controller_hass
    await setup(hass, gx)
    clock, utc, jump = hass.loop.time, dt_util.utcnow, 0
    monkeypatch.setattr(hass.loop, "time", lambda: clock() + jump)
    monkeypatch.setattr(dt_util, "utcnow", lambda: utc() + timedelta(seconds=jump))
    await action(hass, "start_recording")
    jump = 4
    await asyncio.sleep(.05)
    session = await action(hass, "stop_recording")
    options = {"session_id": session["session_id"]}
    chart = (await websocket(hass, "recording_chart", **options))["result"]
    [gap] = [m for m in chart["markers"] if m["kind"] == "gap"]
    assert datetime.fromisoformat(gap["gap_end"]) - datetime.fromisoformat(gap["gap_start"]) == timedelta(seconds=2)
    assert [v for _, v in chart["series"]["grid_power"]] == [300, None, 300]
    assert [gap["gap_start"], None] in chart["series"]["mode"]
    clip = {**options, "start": gap["gap_end"], "end": gap["gap_end"]}
    window = (await websocket(hass, "recording_chart", **clip))["result"]
    assert window["severity"] == {"warning": 1}
    [finding] = window["findings"]
    assert finding["timestamp"] == gap["gap_end"]
    assert finding["sequence"] == gap["sequence"]
    point = (await websocket(hass, "recording_point", sequence=finding["sequence"], **clip))["result"]
    assert point["row"]["kind"] == "gap" and point["row"]["data"]["dropped_samples"] == 1
    assert point["previous"] is point["next"] is None


async def test_failed_verification_remains_a_selectable_fault(controller_hass, gx):
    hass = controller_hass
    await setup(hass, gx)
    await set_mode(hass, "manual")
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == 0)
    await action(hass, "start_recording")
    await gx.control(write_mode="reject")
    await set_mode(hass, "force_charge")
    await wait_for_status(hass, lambda s: s["commands"]["ram"]["state"] == "mismatch")
    session = await action(hass, "stop_recording")
    await gx.control(write_mode="normal")
    options = {"session_id": session["session_id"]}
    chart = (await websocket(hass, "recording_chart", **options))["result"]
    mismatch = next(f for f in chart["findings"] if f["rule"] == "Verification mismatch")
    assert any(m["kind"] == "fault" and m["sequence"] == mismatch["sequence"] for m in chart["markers"])
    point = (await websocket(hass, "recording_point", sequence=mismatch["sequence"], **options))["result"]
    assert point["row"]["data"]["observed"]["value"] == 0
    assert point["decision"]["data"]["target_setpoint_w"] == 3000


async def test_empty_interval_keeps_decision_time_without_claiming_an_observation(controller_hass, gx):
    hass = controller_hass
    await setup(hass, gx)
    await action(hass, "start_recording", profile="long_term")
    await set_mode(hass, "force_charge")
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == 3000)
    await action(hass, "mark_event", comment="earlier")
    await asyncio.sleep(.01)
    stamp = dt_util.utcnow().isoformat()
    await action(hass, "mark_event", comment="later")
    session = await action(hass, "stop_recording")
    bounds = {"session_id": session["session_id"], "start": stamp, "end": stamp}
    chart = (await websocket(hass, "recording_chart", **bounds))["result"]
    assert not chart["markers"] and not chart["findings"]
    point = (await websocket(hass, "recording_point", at=stamp, **bounds))["result"]
    assert point["row"] is point["next"] is point["previous"] is None
    assert point["decision"]["context"] and point["decision"]["timestamp"] < stamp
    assert not point["commands"]


async def test_storage_errors_do_not_surface_private_details(controller_hass, gx, tmp_path):
    hass = controller_hass
    await setup(hass, gx)
    await action(hass, "start_recording")
    saved = await action(hass, "stop_recording")
    options = {"session_id": saved["session_id"]}
    assert (await websocket(hass, "recording_chart", **options))["success"]
    db = next((tmp_path / ".victron_charge_control").glob("*.sqlite"))
    moved = db.rename(db.with_suffix(".offline"))
    try:
        for cmd, extra in (("recording_chart", {}), ("recording_point", {"sequence": 0})):
            response = await websocket(hass, cmd, **options, **extra)
            assert response["error"]["code"] == "recording_storage_unavailable"
            assert str(tmp_path) not in str(response)
    finally:
        moved.rename(db)


async def test_zoom_preserves_effective_plan_and_mode_and_marks_safety_faults(controller_hass, gx):
    hass = controller_hass
    await setup(hass, gx)
    await action(hass, "start_recording")
    await hass.services.async_call("victron_charge_control", "set_fixed_plan_hour", {
        "plan": 1, "hour": (dt_util.now().hour + 2) % 24, "action": "charge",
    }, blocking=True)
    await hass.services.async_call("select", "select_option", {
        "entity_id": "select.victron_charge_control_active_fixed_plan", "option": "1",
    }, blocking=True)
    await set_mode(hass, "manual")
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == 0)
    await action(hass, "mark_event")
    await gx.control(dess=True)
    await wait_for_status(hass, lambda s: s["conflicts"])
    saved = await action(hass, "stop_recording")
    options = {"session_id": saved["session_id"]}
    chart = (await websocket(hass, "recording_chart", **options))["result"]
    assert any(m["kind"] == "fault" for m in chart["markers"])
    stamp = next(m["timestamp"] for m in chart["markers"] if m["kind"] == "marker")
    zoom = (await websocket(hass, "recording_chart", start=stamp, end=stamp, **options))["result"]
    assert zoom["series"]["plan"] == [[stamp, 1]]
    assert zoom["series"]["mode"] == [[stamp, "manual"]]
    assert "grid_power" not in zoom["series"] and "sent" not in zoom["series"]


@pytest.mark.parametrize("mode", ["manual", "auto"])
async def test_chart_tracks_recorded_slot_demand_without_fixed_plan(controller_hass, gx, mode, slot_hour):
    hass = controller_hass
    hass.states.async_set("sensor.surplus", "1000", {"unit_of_measurement": "W"})
    await setup(hass, gx, solar_surplus_entity="sensor.surplus")
    await action(hass, "start_recording")
    await set_mode(hass, mode)
    for slot in ("charge", "pv_charge", "discharge"):
        await hass.services.async_call("victron_charge_control", "set_hour_action", {
            "hour": slot_hour, "action": slot,
        }, blocking=True)
        await eventually(lambda: hass.states.is_state(ACTION, slot))
        await action(hass, "mark_event")
    saved = await action(hass, "stop_recording")
    options = {"session_id": saved["session_id"]}
    chart = (await websocket(hass, "recording_chart", **options))["result"]
    assert {v for _, v in chart["series"]["scheduled"]} >= {"charge", "pv_charge", "discharge"}
    stamp = chart["end"]
    zoom = (await websocket(hass, "recording_chart", start=stamp, end=stamp, **options))["result"]
    assert zoom["series"]["scheduled"] == [[stamp, "discharge"]]


async def test_nearby_gaps_keep_exact_bounds_and_zoom_recovers_grouped_intervals(controller_hass, gx, monkeypatch):
    hass = controller_hass
    await setup(hass, gx)
    clock, utc, jump = hass.loop.time, dt_util.utcnow, 0
    monkeypatch.setattr(hass.loop, "time", lambda: clock() + jump)
    monkeypatch.setattr(dt_util, "utcnow", lambda: utc() + timedelta(seconds=jump))
    await action(hass, "start_recording", duration_minutes=1440)
    for jump in (4, 8, 12, 16, 20, 7200):
        await asyncio.sleep(.05)
    saved = await action(hass, "stop_recording")
    options = {"session_id": saved["session_id"]}
    chart = (await websocket(hass, "recording_chart", **options))["result"]
    gaps = [m for m in chart["markers"] if m["kind"] == "gap"]
    assert sum(m["count"] for m in gaps) == 6
    origin = datetime.fromisoformat(chart["start"])

    def at(seconds):
        return (origin + timedelta(seconds=seconds)).isoformat(timespec="microseconds")

    assert gaps[0]["gap_start"] == at(1) and gaps[0]["gap_end"] == at(3)
    assert gaps[1]["gap_start"] == at(5) and gaps[1]["gap_end"] == at(7)
    [group] = [m for m in gaps if m["count"] > 1]
    assert group["gap_start"] == at(13) and group["group_end"] == at(19)
    zoom = (await websocket(hass, "recording_chart", start=at(13), end=at(19), **options))["result"]
    assert [(m["gap_start"], m["gap_end"]) for m in zoom["markers"] if m["kind"] == "gap"] == [
        (at(13), at(15)), (at(17), at(19)),
    ]


async def test_observed_target_uses_receipt_time_without_replaying_cached_confirmation(controller_hass, gx):
    hass = controller_hass
    await setup(hass, gx)
    await action(hass, "start_recording", profile="long_term")
    await set_mode(hass, "force_charge")
    await wait_for_status(hass, lambda s: s["commands"]["ram"]["state"] == "confirmed")
    saved = await action(hass, "stop_recording")
    options = {"session_id": saved["session_id"]}
    rows = await recording_rows(hass, saved["session_id"])
    ram = {r["data"]["transition"]: r for r in rows if r["kind"] == "command" and r["data"]["role"] == "ram"}
    received = ram["readback"]["data"]["observed"]["received_at"]
    chart = (await websocket(hass, "recording_chart", **options))["result"]
    assert [received, 3000] in chart["series"]["observed"]
    for phase in ("readback", "confirmed"):
        stamp = ram[phase]["timestamp"]
        assert received < stamp
        zoom = (await websocket(hass, "recording_chart", start=stamp, end=stamp, **options))["result"]
        assert "observed" not in zoom["series"]


async def test_command_limit_retains_older_selection_and_latest_transitions(controller_hass, gx):
    hass = controller_hass
    await setup(hass, gx)
    await set_mode(hass, "manual")
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == 0)
    await action(hass, "start_recording")
    async with connection(gx, "test-reports") as publisher:
        await gx.control(write_mode="timeout")
        await set_mode(hass, "force_charge")
        await wait_for_status(hass, lambda s: s["commands"]["ram"]["state"] == "sent")
        # Let HA drain each burst so recorder backpressure cannot hide the chart limit.
        for batch in batched([*range(1, 120), 3000], 20):
            for value in batch:
                publisher.publish(f"N/aabbccddeeff/{RAM}", '{"value": %d}' % value)
            await wait_for_status(hass, lambda s: s["observed"]["ram"] == batch[-1])
            await hass.async_block_till_done()
        await gx.control(write_mode="normal")
    saved = await action(hass, "stop_recording")
    assert saved["dropped_events"] == 0
    rows = await recording_rows(hass, saved["session_id"])
    ref = next(r["data"]["decision_id"] for r in rows if r["kind"] == "command"
               and r["data"]["role"] == "ram" and r["data"]["transition"] == "sent")
    commands = [r for r in rows if r["kind"] == "command" and r["data"]["decision_id"] == ref]
    assert len(commands) >= 101
    for count in (100, 101):
        options = {"session_id": saved["session_id"], "end": commands[count - 1]["timestamp"]}
        assert (await websocket(hass, "recording_chart", **options))["success"]
        point = (await websocket(hass, "recording_point", sequence=commands[0]["sequence"], **options))["result"]
        assert point["commands_truncated"] is (count == 101)
        expected = [commands[0], *commands[count - 99:count]]
        assert [r["sequence"] for r in point["commands"]] == [r["sequence"] for r in expected]


async def test_incident_recovery_and_early_stop_are_changes_not_new_faults(controller_hass, gx):
    hass = controller_hass
    await setup(hass, gx)
    assert (await websocket(hass, action="configure", automatic_enabled=True, before_minutes=0))["success"]
    for lost in (True, False):
        await gx.control(lost_soc=lost)
        await wait_for_status(hass, lambda s: ("soc" in s["required_unavailable"]) == lost)
        await hass.async_block_till_done()
    saved = await action(hass, "stop_recording")
    rows = await recording_rows(hass, saved["session_id"])
    incidents = [r for r in rows if r["kind"] == "incident"]
    assert [r["data"]["phase"] for r in incidents] == ["trigger", "recovered", "early_stop"]
    for row, kind in zip(incidents, ("fault", "change", "change"), strict=True):
        bounds = {"session_id": saved["session_id"], "start": row["timestamp"], "end": row["timestamp"]}
        chart = (await websocket(hass, "recording_chart", **bounds))["result"]
        assert any(m["kind"] == kind and m["sequence"] == row["sequence"] for m in chart["markers"])
