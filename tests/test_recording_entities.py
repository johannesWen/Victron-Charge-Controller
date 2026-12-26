"""Optional recording diagnostics through Home Assistant and the simulated GX."""

import asyncio
from datetime import datetime, timedelta
from pathlib import Path
import shutil
from threading import Event
from unittest.mock import patch

import pytest
import yaml
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component

from custom_components.victron_charge_control.const import DOMAIN
from dev.gx.tests.test_protocol import eventually, traffic

from .test_gx_actions import OPTIMIZED, bound_entry, configured_entry, notifications as notifications, set_mode
from .test_gx_flow import connect_gx, controller_hass as controller_hass, finish_review, gx as gx
from .test_gx_stop_rehearsal import wait_for_status
from .test_recording import action, websocket
from .test_recording_storage import manage

BINARY = "binary_sensor.victron_charge_control_"
SENSOR = "sensor.victron_charge_control_"
ACTIVE = BINARY + "recording_active"
RING = BINARY + "ring_buffer_active"
ERROR = BINARY + "recording_error"
REMAINING = SENSOR + "recording_remaining"
COUNT = SENSOR + "recordings_count"
STORAGE = SENSOR + "recording_storage_used"
LAST = SENSOR + "last_recording"
DROPS = SENSOR + "dropped_samples"
ENTITIES = (ACTIVE, RING, ERROR, REMAINING, COUNT, STORAGE, LAST, DROPS)


@pytest.mark.parametrize("installation", ["fresh", "upgrade"])
async def test_recording_and_entities_are_opt_in(controller_hass, gx, installation):
    hass = controller_hass
    registry = er.async_get(hass)
    if installation == "fresh":
        hass.states.async_set("sensor.epex_spot", "5", {"unit_of_measurement": "ct/kWh"})
        flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        await connect_gx(hass, gx, flow["flow_id"])
        entry = (await finish_review(hass, flow["flow_id"]))["result"]
    else:
        entry = configured_entry(hass, gx)
        await hass.config_entries.async_add(entry)

    idle = await action(hass, "recording_status")
    assert not idle["active"] and not idle["ring_enabled"] and not idle["automatic_enabled"]
    assert idle["storage_bytes"] == idle["recording_count"] == 0

    def registered(domain, key):
        entity_id = registry.async_get_entity_id(domain, DOMAIN, f"{entry.entry_id}_{key}")
        assert entity_id is not None, key
        row = registry.async_get(entity_id)
        assert row.config_entry_id == entry.entry_id
        return row

    mode = registered("select", "control_mode")
    assert mode.device_id is not None
    for domain, key in (
        ("binary_sensor", "recording_active"),
        ("binary_sensor", "ring_buffer_active"),
        ("binary_sensor", "recording_error"),
        ("sensor", "recording_remaining"),
        ("sensor", "recordings_count"),
        ("sensor", "recording_storage_used"),
        ("sensor", "last_recording"),
        ("sensor", "dropped_samples"),
    ):
        row = registered(domain, key)
        assert row.disabled_by == er.RegistryEntryDisabler.INTEGRATION
        assert row.entity_category == "diagnostic"
        assert row.device_id == mode.device_id
        assert hass.states.get(row.entity_id) is None


async def enable_entities(hass, entry):
    registry = er.async_get(hass)
    for entity in ENTITIES:
        registry.async_update_entity(entity, disabled_by=None)
    assert await hass.config_entries.async_reload(entry.entry_id)


async def test_enabling_entities_keeps_recorder_idle_and_exposes_only_scalars(controller_hass, gx):
    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        # Compare two equivalent controller setups, including the opt-in reload.
        def requests():
            return [topic for _, topic in traffic(gx) if topic.startswith(("R/", "W/"))]

        baseline = requests()
        await enable_entities(hass, entry)
        for entity in ENTITIES:
            state = hass.states.get(entity)
            assert state.attributes.keys() <= {"friendly_name", "unit_of_measurement", "device_class"}
            if entity in (ACTIVE, RING, ERROR):
                assert state.state == "off"
            elif entity == LAST:
                assert state.state == "unknown"
            else:
                assert float(state.state) == 0
        assert hass.states.get(ERROR).attributes["device_class"] == "problem"
        assert hass.states.get(REMAINING).attributes["unit_of_measurement"] == "s"
        assert hass.states.get(REMAINING).attributes["device_class"] == "duration"
        assert hass.states.get(STORAGE).attributes["unit_of_measurement"] == "MB"
        assert hass.states.get(LAST).attributes["device_class"] == "timestamp"
        idle = await action(hass, "recording_status")
        assert not idle["active"] and not idle["ring_enabled"] and idle["storage_bytes"] == 0
        assert baseline and sorted(requests()[len(baseline):]) == sorted(baseline)


async def test_unreadable_catalog_is_unavailable_until_recovery(controller_hass, gx, tmp_path):
    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        await action(hass, "start_recording")
        saved = await action(hass, "stop_recording")
        private = tmp_path / f".{DOMAIN}"
        private.chmod(0o755)
        await enable_entities(hass, entry)
        assert hass.states.is_state(ERROR, "on")
        assert (await action(hass, "recording_status"))["last_error_code"] == "recording_storage_unavailable"
        for entity in ENTITIES:
            if entity != ERROR:
                assert hass.states.is_state(entity, "unavailable")
        private.chmod(0o700)
        recovered = await action(hass, "recording_status")
        assert recovered["session_id"] == saved["session_id"]
        assert hass.states.is_state(ERROR, "off")
        assert hass.states.is_state(ACTIVE, "off")
        assert hass.states.is_state(COUNT, "1")
        assert float(hass.states.get(STORAGE).state) == recovered["storage_bytes"] / 1_000_000


@pytest.mark.parametrize("profile,first_sample,missed,final_missed", [
    ("high_detail", 1, 29, 898),
    ("long_term", 0, 0, 29),
])
async def test_progress_updates_are_bounded_and_report_missed_samples(
    controller_hass, gx, monkeypatch, profile, first_sample, missed, final_missed,
):
    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        await enable_entities(hass, entry)
        now = hass.loop.time
        jump = 0
        monkeypatch.setattr(hass.loop, "time", lambda: now() + jump)
        started = await action(hass, "start_recording", duration_minutes=15, profile=profile)
        assert hass.states.is_state(ACTIVE, "on")
        assert hass.states.is_state(LAST, "unknown")
        assert hass.states.is_state(REMAINING, "900")
        assert hass.states.is_state(COUNT, "0")
        storage = hass.states.get(STORAGE).state
        assert float(storage) == started["storage_bytes"] / 1_000_000 > 0
        jump = 1
        await asyncio.sleep(.05)
        assert (await action(hass, "recording_status"))["samples"] == first_sample
        assert hass.states.is_state(REMAINING, "900")
        assert hass.states.is_state(STORAGE, storage)
        jump = 31
        await eventually(lambda: hass.states.is_state(REMAINING, "869"))
        active = (await websocket(hass))["result"]["status"]
        assert active["dropped_samples"] == missed
        assert hass.states.is_state(DROPS, str(missed))
        assert hass.states.is_state(ERROR, "off")
        jump = 902
        await eventually(lambda: hass.states.is_state(ACTIVE, "off"))
        saved = await action(hass, "recording_status")
        assert saved["reason"] == "completed" and saved["dropped_samples"] == final_missed
        assert hass.states.is_state(REMAINING, "0")
        assert hass.states.is_state(COUNT, "1")
        assert hass.states.is_state(DROPS, str(final_missed))
        assert hass.states.is_state(LAST, datetime.fromisoformat(saved["started_at"]).isoformat(timespec="seconds"))


async def test_ring_save_eviction_and_deletion_follow_the_card(controller_hass, gx):
    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        await enable_entities(hass, entry)
        configured = (await websocket(hass, action="configure", ring_enabled=True, recording_limit=1))["result"]
        assert configured["status"]["ring_active"] and hass.states.is_state(RING, "on")
        await action(hass, "mark_event", comment="private note")
        saved = await action(hass, "save_ring_buffer")
        assert hass.states.is_state(ACTIVE, "off")
        assert hass.states.is_state(COUNT, "1")
        assert hass.states.is_state(LAST, datetime.fromisoformat(saved["started_at"]).isoformat(timespec="seconds"))

        started = (await websocket(hass, action="start"))["result"]
        assert not started["recordings"]
        assert hass.states.is_state(ACTIVE, "on") and hass.states.is_state(RING, "on")
        assert hass.states.is_state(COUNT, "0") and hass.states.is_state(LAST, "unknown")
        stopped = (await websocket(hass, action="stop"))["result"]["status"]
        assert stopped["last_recording"] == stopped["started_at"]
        assert hass.states.is_state(ACTIVE, "off") and hass.states.is_state(COUNT, "1")
        for entity in ENTITIES:
            state = hass.states.get(entity)
            assert state.attributes.keys() <= {"friendly_name", "unit_of_measurement", "device_class"}
            for secret in ("private note", stopped["session_id"], entry.entry_id, gx.password):
                assert secret not in repr(state)

        deleted = (await manage(hass, "delete", stopped["session_id"], confirm=True))["result"]
        assert not deleted["recordings"] and deleted["status"]["last_recording"] is None
        assert hass.states.is_state(COUNT, "0") and hass.states.is_state(LAST, "unknown")
        assert float(hass.states.get(STORAGE).state) == deleted["status"]["storage_bytes"] / 1_000_000
        assert (await websocket(hass, action="configure", ring_enabled=False))["success"]
        assert hass.states.is_state(RING, "off")


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_documented_alert_responds_to_storage_failures_only(controller_hass, gx, tmp_path, notifications):
    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        await enable_entities(hass, entry)
        guide = Path(__file__).resolve().parents[1] / "docs/reference/entities.md"
        section = (await asyncio.to_thread(guide.read_text)).split("### Recording storage alert", 1)[1]
        example = section.split("```yaml\n", 1)[1].split("```", 1)[0]
        assert await async_setup_component(hass, "persistent_notification", {})
        assert await async_setup_component(hass, "automation", {"automation": [yaml.safe_load(example)]})
        await hass.async_start()
        await action(hass, "start_recording")
        await set_mode(hass, "manual")
        await gx.control(mqtt_outage=True)
        await wait_for_status(hass, lambda s: s["latched"] and not s["connected"])
        assert hass.states.is_state(ACTIVE, "on")
        assert hass.states.is_state(ERROR, "off")
        assert "victron_recording_alert" not in notifications
        with patch("shutil.disk_usage", side_effect=PermissionError("private-path")):
            failed = await action(hass, "stop_recording")
        assert failed["last_error_code"] == "recording_storage_unavailable"
        assert hass.states.is_state(ACTIVE, "off") and hass.states.is_state(ERROR, "on")
        assert hass.states.is_state(COUNT, "1")
        await eventually(lambda: "victron_recording_alert" in notifications)
        assert "private-path" not in str([hass.states.get(entity) for entity in ENTITIES])
        await action(hass, "start_recording")
        assert hass.states.is_state(ERROR, "off") and hass.states.is_state(ACTIVE, "on")
        await action(hass, "stop_recording")
        with patch("shutil.disk_usage", return_value=shutil.disk_usage(tmp_path)._replace(free=0)):
            with pytest.raises(ServiceValidationError, match="Insufficient"):
                await action(hass, "start_recording")
        assert (await action(hass, "recording_status"))["last_error_code"] == "recording_insufficient_space"
        assert hass.states.is_state(ERROR, "on") and hass.states.is_state(ACTIVE, "off")


async def test_selected_entities_resume_with_manual_recording_after_upgrade(controller_hass, gx):
    hass = controller_hass
    registry = er.async_get(hass)
    async with bound_entry(hass, gx) as entry:
        for entity in (ACTIVE, RING, REMAINING, DROPS):
            registry.async_update_entity(entity, disabled_by=None)
        assert (await websocket(hass, action="configure", ring_enabled=True))["success"]
        started = await action(hass, "start_recording", duration_minutes=15, profile="standard")
        assert await hass.config_entries.async_unload(entry.entry_id)
        hass.config_entries.async_update_entry(entry, minor_version=2)
        later = datetime.fromisoformat(started["started_at"]) + timedelta(seconds=121)
        with patch("homeassistant.util.dt.utcnow", return_value=later):
            assert await hass.config_entries.async_setup(entry.entry_id)
            assert entry.minor_version == 3
            resumed = await action(hass, "recording_status")
            assert resumed["active"] and resumed["ring_active"]
            assert hass.states.is_state(ACTIVE, "on") and hass.states.is_state(RING, "on")
            assert hass.states.is_state(REMAINING, "779") and resumed["remaining_seconds"] == 779
            assert hass.states.is_state(DROPS, "24") and resumed["dropped_samples"] == 24
            assert hass.states.get(ERROR) is None
            await action(hass, "stop_recording")
            assert hass.states.is_state(ACTIVE, "off") and hass.states.is_state(RING, "on")
            assert hass.states.is_state(REMAINING, "0") and hass.states.is_state(DROPS, "24")


async def test_remaining_is_zero_during_slow_finalization(controller_hass, gx):
    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        await enable_entities(hass, entry)
        await action(hass, "start_recording", profile="long_term")
        started, resume = Event(), Event()
        disk_usage = shutil.disk_usage

        def slow_disk(path):
            if str(path).endswith(f".{DOMAIN}"):
                started.set()
                resume.wait(5)
            return disk_usage(path)

        with patch("shutil.disk_usage", slow_disk):
            stop = asyncio.create_task(action(hass, "stop_recording"))
            try:
                assert await asyncio.to_thread(started.wait, 2)
                saving = await action(hass, "recording_status")
                assert saving["active"] and saving["remaining_seconds"] == 0
                assert hass.states.is_state(ACTIVE, "on") and hass.states.is_state(REMAINING, "0")
            finally:
                resume.set()
                await stop
        assert hass.states.is_state(ACTIVE, "off") and hass.states.is_state(COUNT, "1")
