"""Review findings from completed Home Assistant recordings against simulated GX evidence."""

import asyncio
from datetime import UTC, datetime, timedelta
import json
from time import time
from unittest.mock import patch

import pytest

from dev.gx.tests.test_protocol import RAM, connection, traffic

from .test_gx_actions import OPTIMIZED, bound_entry, set_mode
from .test_gx_flow import controller_hass as controller_hass, gx as gx
from .test_gx_stop_rehearsal import wait_for_status
from .test_measurements import setup
from .test_recent_history import marker_api as marker_api
from .test_recording import action, recording_rows, websocket
from .test_recording_export import download, preview

pytestmark = pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)


async def test_rejected_command_links_to_readback_in_copied_report_and_zip(controller_hass, gx, marker_api):
    hass = controller_hass
    await setup(hass, gx)
    await set_mode(hass, "manual")
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == 0)
    await action(hass, "start_recording")
    await gx.control(write_mode="reject")
    await set_mode(hass, "force_charge")
    await wait_for_status(hass, lambda s: s["commands"]["ram"]["state"] == "mismatch")
    session = await action(hass, "stop_recording")
    files = await download(marker_api, session)
    commands = [json.loads(line) for line in files["commands.jsonl"].splitlines()]
    [deviation] = [row for row in commands if row["data"]["transition"] == "mismatch"]
    report = (await preview(marker_api, session, action="report"))["report"]
    assert report == files["report.md"].decode()
    assert json.loads(files["metadata.json"])["severity"] == {"warning": 1}
    assert (f'{deviation["timestamp"]} #{deviation["sequence"]} warning · Verification mismatch v1'
            ' · valid readback differs from effective target · ram effective 3000 W, observed 0 W') in report
    assert "Possible competing writer" not in report


async def test_two_timeouts_count_only_inside_selected_interval(controller_hass, gx, marker_api):
    hass = controller_hass
    await setup(hass, gx)
    await set_mode(hass, "manual")
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == 0)
    await action(hass, "start_recording")
    await gx.control(write_mode="timeout")
    await set_mode(hass, "force_charge")
    await wait_for_status(hass, lambda s: s["latched"])
    await gx.control(write_mode="normal")
    session = await action(hass, "stop_recording")
    files = await download(marker_api, session)
    commands = [json.loads(line) for line in files["commands.jsonl"].splitlines()]
    first, second = [row for row in commands if row["data"]["transition"] == "timeout"]
    report = files["report.md"].decode()
    assert report.count("Watchdog stop v1") == 1
    assert (f'#{second["sequence"]} warning · Repeated timeouts v1 · 2 consecutive timeouts for one role'
            f' · ram · first #{first["sequence"]}') in report
    clipped = await preview(marker_api, session, action="report", start=second["timestamp"])
    assert "Repeated timeouts" not in clipped["report"]
    assert "Command timeout v1" in clipped["report"]


async def test_competing_writer_requires_confirmed_conflict_and_never_names_writer(controller_hass, gx, marker_api):
    hass = controller_hass
    await setup(hass, gx)
    await action(hass, "start_recording")
    await set_mode(hass, "manual")
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == 0)
    await gx.control(grid=4100, battery=-2500)
    await wait_for_status(hass, lambda s: s["measured"]["battery_power"] == -2500)
    await action(hass, "mark_event", comment="private note")
    async with connection(gx, "private-writer") as other:
        other.publish(f"W/aabbccddeeff/{RAM}", '{"value":450}')
        await wait_for_status(hass, lambda s: s["latched"] and s["conflict"])
    session = await action(hass, "stop_recording")
    before = traffic(gx)
    trace_index = len(gx.trace)
    files = await download(marker_api, session)
    events = [json.loads(line) for line in files["events.jsonl"].splitlines()]
    marker = next(row for row in events if row["kind"] == "marker")
    normal = await preview(marker_api, session, end=marker["timestamp"])
    assert not normal["severity"]
    assert traffic(gx) == before
    assert not any("Received SUBSCRIBE" in line for line in gx.trace[trace_index:])
    report = files["report.md"].decode()
    assert "private" not in report
    assert report.count("Possible competing writer v1") == 1
    assert "RAM ownership conflict confirmed" in report
    assert json.loads(files["metadata.json"])["severity"] == {"critical": 1, "warning": 1}


async def test_stale_and_absent_sensors_count_quality_changes_without_private_text(controller_hass, gx, marker_api):
    hass = controller_hass
    meter = "sensor.private_meter"
    watts = {"unit_of_measurement": "W"}
    with patch("time.time", return_value=time() - 180):
        hass.states.async_set(meter, "0", watts)
    await setup(hass, gx, grid_power_entity=meter, solar_surplus_entity="sensor.private_solar")
    await action(hass, "start_recording")
    hass.states.async_set(meter, "0", watts)
    hass.states.async_set(meter, "unavailable")
    hass.states.async_set(meter, "unavailable")
    hass.states.async_set(meter, "private text", watts)
    hass.states.async_remove(meter)
    await hass.async_block_till_done()
    session = await action(hass, "stop_recording")
    for variant in ("personal", "support"):
        files = await download(marker_api, session, variant=variant)
        report = files["report.md"].decode()
        assert "private" not in report
        assert json.loads(files["metadata.json"])["severity"] == {"warning": 5}
        assert "Stale sensor v1" in report
        assert "grid_power stale" in report and "solar_surplus missing" in report
        assert report.count("grid_power unavailable") == 1
        assert "grid_power invalid" in report and "grid_power removed" in report


async def test_exact_500_w_alternations_need_six_steps_and_no_action_change(controller_hass, gx, marker_api):
    hass = controller_hass
    await setup(hass, gx)
    await action(hass, "start_recording")
    await set_mode(hass, "force_charge")
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == 3000)
    for power in (3400, 3000) + (3500, 3000) * 3:
        await hass.services.async_call("number", "set_value", {
            "entity_id": "number.victron_charge_control_charge_power", "value": power,
        }, blocking=True)
        await wait_for_status(hass, lambda s: s["observed"]["ram"] == power)
    session = await action(hass, "stop_recording")
    files = await download(marker_api, session)
    decisions = [json.loads(line) for line in files["decisions.jsonl"].splitlines()]
    first_step = next(row for row in decisions if row["data"]["target_setpoint_w"] == 3500)
    assert not (await preview(marker_api, session, start=first_step["timestamp"]))["severity"]
    assert json.loads(files["metadata.json"])["severity"] == {"warning": 1}
    report = files["report.md"].decode()
    assert "Target oscillation v1 · 6 alternating steps ≥500 W in 120 s" in report
    assert f'first step #{first_step["sequence"]}' in report


async def test_large_steps_and_alternating_actions_have_distinct_thresholds(controller_hass, gx, marker_api):
    hass = controller_hass
    await setup(hass, gx)
    await action(hass, "start_recording")
    await set_mode(hass, "force_charge")
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == 3000)
    for index, power in enumerate((0, 3000) * 3):
        await set_mode(hass, "force_charge" if power else "manual")
        await wait_for_status(hass, lambda s: s["observed"]["ram"] == power)
        if index == 3:
            await action(hass, "mark_event")
    session = await action(hass, "stop_recording")
    files = await download(marker_api, session)
    events = [json.loads(line) for line in files["events.jsonl"].splitlines()]
    marker = next(row for row in events if row["kind"] == "marker")
    portion = (await preview(marker_api, session, action="report", end=marker["timestamp"]))["report"]
    assert "Large target changes v1 · 4 steps ≥1000 W in 120 s" in portion
    assert "oscillation" not in portion
    report = files["report.md"].decode()
    assert "Action oscillation v1 · 6 alternating action changes in 120 s" in report
    assert "Target oscillation v1" in report
    assert json.loads(files["metadata.json"])["severity"] == {"warning": 2, "observation": 1}


async def test_protection_counts_entries_only_and_preserves_solar_only_reason(controller_hass, gx, marker_api):
    hass = controller_hass
    hass.states.async_set("sensor.surplus", "1500", {"unit_of_measurement": "W"})
    await setup(hass, gx, solar_surplus_entity="sensor.surplus")
    await hass.services.async_call("number", "set_value", {
        "entity_id": "number.victron_charge_control_min_soc", "value": 20,
    }, blocking=True)
    await action(hass, "start_recording")
    await set_mode(hass, "force_discharge")
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == -4500)
    for index in range(3):
        for soc in (20, 20.1, 21, 22):
            await gx.control(soc=soc)
            await wait_for_status(hass, lambda s: s["measured"]["soc"] == soc and s["observed"]["ram"] == -1500)
        if index == 1:
            await action(hass, "mark_event")
        await gx.control(soc=23)
        await wait_for_status(hass, lambda s: s["observed"]["ram"] == -4500)
    session = await action(hass, "stop_recording")
    files = await download(marker_api, session)
    events = [json.loads(line) for line in files["events.jsonl"].splitlines()]
    marker = next(row for row in events if row["kind"] == "marker")
    assert not (await preview(marker_api, session, end=marker["timestamp"]))["severity"]
    assert json.loads(files["metadata.json"])["severity"] == {"observation": 1}
    report = files["report.md"].decode()
    assert "Frequent SOC protection v1 · 3 entries in 600 s" in report
    assert "solar_only at 20% · discharge · target -1500 W" in report


async def test_restart_finding_uses_only_the_included_gap(controller_hass, gx, marker_api):
    hass = controller_hass
    entry = await setup(hass, gx)
    started = datetime(2027, 1, 1, tzinfo=UTC)
    with patch("homeassistant.util.dt.utcnow", return_value=started):
        await action(hass, "start_recording", profile="standard")
        assert await hass.config_entries.async_unload(entry.entry_id)
    with patch("homeassistant.util.dt.utcnow", return_value=started + timedelta(seconds=30)):
        assert await hass.config_entries.async_setup(entry.entry_id)
        session = await action(hass, "stop_recording")
    files = await download(marker_api, session, start="2027-01-01T00:00:10Z", end="2027-01-01T00:00:19Z")
    [gap] = [json.loads(line) for line in files["events.jsonl"].splitlines() if json.loads(line)["kind"] == "gap"]
    assert json.loads(files["metadata.json"])["severity"] == {"warning": 1}
    report = files["report.md"].decode()
    assert f'2027-01-01T00:00:19.000000+00:00 #{gap["sequence"]} warning · Recording gap v1' in report
    assert "restart · 10–19 s · dropped samples 2 · dropped events 0 · unknown loss True" in report


async def test_long_report_counts_every_finding_and_identifies_rule_version(controller_hass, gx, marker_api):
    hass = controller_hass
    meter = "sensor.local_meter"
    watts = {"unit_of_measurement": "W"}
    hass.states.async_set(meter, "0", watts)
    await setup(hass, gx, grid_power_entity=meter)
    await action(hass, "start_recording")
    for _ in range(52):
        hass.states.async_set(meter, "unavailable")
        hass.states.async_set(meter, "0", watts)
    await hass.async_block_till_done()
    session = await action(hass, "stop_recording")
    files = await download(marker_api, session)
    report = files["report.md"].decode()
    assert "Critical 0 · Warnings 52 · Observations 0" in report
    assert report.count("Sensor unavailable v1") == 50
    assert json.loads(files["metadata.json"])["analysis_version"] == 1


async def test_unconfigured_grid_and_inactive_inputs_are_not_missing_sensors(controller_hass, gx, marker_api):
    hass = controller_hass
    async with bound_entry(hass, gx):
        await action(hass, "start_recording")
        session = await action(hass, "stop_recording")
        assert not (await preview(marker_api, session))["severity"]


async def test_zoom_uses_prior_grid_source_without_counting_out_of_range_events(controller_hass, gx, marker_api):
    hass = controller_hass
    async with bound_entry(hass, gx):
        await action(hass, "start_recording", profile="long_term")
        for outage in (True, False):
            await gx.control(mqtt_outage=outage)
            await wait_for_status(hass, lambda s: s["connected"] != outage)
        saved = await action(hass, "stop_recording")
        rows = await recording_rows(hass, saved["session_id"])
        changes = [r for r in rows if r["kind"] == "change" and "grid_power" in r["data"]]
        assert {r["data"]["grid_power"]["state"] for r in changes} >= {"disconnected", "missing"}
        for row in changes:
            bounds = {"start": row["timestamp"], "end": row["timestamp"]}
            chart = (await websocket(hass, "recording_chart", session_id=saved["session_id"], **bounds))["result"]
            report = await preview(marker_api, saved, action="report", **bounds)
            assert all("grid_power" not in f["evidence"] for f in chart["findings"])
            assert "grid_power disconnected" not in report["report"] and "grid_power missing" not in report["report"]
            assert (await preview(marker_api, saved, **bounds))["severity"] == chart["severity"]
            for finding in chart["findings"]:
                assert finding["evidence"] in report["report"]


@pytest.mark.parametrize("extra", [0, .000001])
@pytest.mark.parametrize("steps,rules", [
    (4, ["Large target changes"]),
    (6, ["Action oscillation", "Target oscillation"]),
])
async def test_pattern_window_counts_exactly_120_seconds(controller_hass, gx, marker_api, steps, rules, extra):
    hass = controller_hass
    await setup(hass, gx)
    start = hass.loop.time()
    with patch.object(hass.loop, "time", lambda: start):
        await action(hass, "start_recording", profile="long_term")
    await set_mode(hass, "force_charge")
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == 3000)
    # Binary float subtraction gives 128.000006 - 8.000006 > 120.
    origin = start + 8.000006
    with patch.object(hass.loop, "time", lambda: origin + elapsed):
        for elapsed in range(0, 120, 10):
            # Service the sampler on time so a recording gap cannot reset the pattern.
            await asyncio.sleep(0)
            if elapsed < (steps - 1) * 20 and elapsed % 20 == 0:
                await set_mode(hass, "manual" if elapsed % 40 == 0 else "force_charge")
        elapsed = 120 + extra
        await set_mode(hass, "force_charge")
        saved = await action(hass, "stop_recording")
    files = await download(marker_api, saved)
    report = files["report.md"].decode()
    assert "Recording gap" not in report
    for rule in rules:
        assert (rule in report) is (extra == 0)


@pytest.mark.parametrize("extra", [0, .000001])
async def test_protection_entry_window_counts_exactly_600_seconds(controller_hass, gx, marker_api, extra):
    hass = controller_hass
    await setup(hass, gx)
    await action(hass, "start_recording", profile="long_term")
    await set_mode(hass, "force_charge")
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == 3000)
    origin = hass.loop.time()
    with patch.object(hass.loop, "time", lambda: origin + elapsed):
        for elapsed in range(0, 601, 10):
            await asyncio.sleep(0)
            if elapsed % 150 == 0:
                limit = 60 if elapsed % 300 == 0 else 95
                if elapsed == 600:
                    elapsed += extra
                await hass.services.async_call("number", "set_value", {
                    "entity_id": "number.victron_charge_control_max_soc", "value": limit,
                }, blocking=True)
        saved = await action(hass, "stop_recording")
    files = await download(marker_api, saved)
    report = files["report.md"].decode()
    assert "Recording gap" not in report
    assert ("Frequent SOC protection" in report) is (extra == 0)
