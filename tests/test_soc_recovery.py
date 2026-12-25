"""GX minimum SOC recovery through Home Assistant and simulated MQTT observations."""

import asyncio
import json
import time
from contextlib import asynccontextmanager
from datetime import UTC, timedelta
from pathlib import Path
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

import pytest

from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import CoreState, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.storage import Store
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from homeassistant.util.file import WriteError

from custom_components.victron_charge_control.const import CONF_GX_MINIMUM_SOC_ENTITY, DOMAIN, RAM_REFRESH_SECONDS

from .test_next_tick import number
from .test_ram_setpoint import PERMANENT, RAM
from .test_tariffs import select_mode, start_hass  # noqa: F401

GX = "number.gx_minimum_soc"
SOC = "sensor.battery_soc"
ACTION = "sensor.victron_charge_control_desired_action"


def schedule_test_start(monkeypatch):
    """Keep HA event timestamps and control ticks on one clock inside the selected local hour."""
    monkeypatch.setattr("homeassistant.core.time", Mock(wraps=time, time=lambda: dt_util.now().timestamp()))
    return dt_util.now(dt_util.DEFAULT_TIME_ZONE).replace(minute=10, second=0, microsecond=0)


@pytest.fixture
def restart_hass(start_hass, monkeypatch):
    """Keep the per-entry plan on disk across isolated HA instances."""
    monkeypatch.setattr("custom_components.victron_charge_control.coordinator.Store", Store)
    return start_hass


@pytest.fixture
def plan_read_error(restart_hass, monkeypatch):
    """Make only the integration's plan Store temporarily unreadable."""
    unavailable = asyncio.Event()

    class PlanStore(Store):
        async def async_load(self):
            if unavailable.is_set():
                raise OSError("Temporary plan read failure")
            return await super().async_load()

    monkeypatch.setattr("custom_components.victron_charge_control.coordinator.Store", PlanStore)
    return unavailable


async def retry_plan_read(hass, coord, plan_read_error):
    """Make storage available at the next RAM watchdog deadline."""
    plan_read_error.clear()
    clock = hass.loop.time
    with patch.object(hass.loop, "time", lambda: clock() + RAM_REFRESH_SECONDS):
        await coord.async_refresh()


@asynccontextmanager
async def stalled_plan_retry(hass, coord, plan_read_error):
    """Deliver simulated entity updates while the real plan Store is waiting."""
    reading, finish = asyncio.Event(), asyncio.Event()
    load = coord._store.async_load

    async def delayed_read():
        reading.set()
        await finish.wait()
        return await load()

    with patch.object(coord._store, "async_load", delayed_read):
        retry = asyncio.create_task(retry_plan_read(hass, coord, plan_read_error))
        try:
            await asyncio.wait_for(reading.wait(), 2)
            yield
        finally:
            finish.set()
            await retry


async def test_recovery_with_no_saved_offset_charges_one_point_above_the_live_minimum(start_hass):
    async with start_hass(
        0, 0, "5", pricing={"gx_minimum_soc_entity": GX},
        extra_states={GX: ("20", {"unit_of_measurement": "%"})},
    ) as (hass, coord):
        await number(coord, "min_soc").async_set_native_value(30)
        await select_mode(hass, "manual")

        for soc, action, watts, target in (
            (18.1, "idle", 0, None),
            (18, "charge", 3000, 21),
            (20, "charge", 3000, 21),
            (21, "idle", 0, None),
        ):
            hass.states.async_set(SOC, str(soc))
            await coord.async_refresh()
            status = hass.states.get(ACTION)
            assert status.state == action
            assert status.attributes.get("soc_recovery_target") == target
            assert float(hass.states.get(RAM).state) == watts


@pytest.mark.parametrize("mode", ["auto", "manual"])
@pytest.mark.parametrize(("slot", "slot_watts"), [
    ("discharge", -3000), ("pv_charge", 0), ("charge", 3000),
])
async def test_recovery_preempts_and_resumes_the_current_slot(start_hass, mode, slot, slot_watts):
    async with start_hass(
        0, 0, "5", pricing={"gx_minimum_soc_entity": GX, "solar_surplus_entity": "sensor.surplus"},
        extra_states={
            GX: ("20", {"unit_of_measurement": "%"}),
            "sensor.surplus": ("0", {"device_class": "power", "unit_of_measurement": "W"}),
        },
    ) as (hass, coord):
        await select_mode(hass, mode)
        await hass.services.async_call("victron_charge_control", "set_hour_action", {
            "hour": dt_util.now().hour, "action": slot,
        }, blocking=True)
        for soc, action, watts, target in (
            (19, slot, slot_watts, None),
            (17, "charge", 3000, 21),
            (20, "charge", 3000, 21),
            (21, slot, slot_watts, None),
            (18, "charge", 3000, 21),
        ):
            hass.states.async_set(SOC, str(soc))
            await coord.async_refresh()
            status = hass.states.get(ACTION)
            assert status.state == action
            assert status.attributes.get("soc_recovery_target") == target
            assert float(hass.states.get(RAM).state) == watts


@pytest.mark.parametrize("underway", [True, False])
async def test_restart_at_intermediate_soc_resumes_only_unfinished_recovery(restart_hass, underway):
    states = {GX: ("20", {"unit_of_measurement": "%"}), SOC: ("20.5", {})}
    async with restart_hass(
        0, 0, "5", pricing={"gx_minimum_soc_entity": GX}, extra_states=states,
    ) as (hass, coord):
        await select_mode(hass, "manual")
        if underway:
            hass.states.async_set(SOC, "18")
            await coord.async_refresh()
            hass.states.async_set(SOC, "20.5")
        await coord.async_refresh()
        assert float(hass.states.get(RAM).state) == (3000 if underway else 0)

    async with restart_hass(0, 0, "5", extra_states=states) as (hass, _):
        status = hass.states.get(ACTION)
        assert status.state == ("charge" if underway else "idle")
        assert status.attributes["soc_recovery_target"] == (21 if underway else None)
        assert status.attributes["soc_recovery_pause_reason"] is None
        assert float(hass.states.get(RAM).state) == (3000 if underway else 0)


@pytest.mark.parametrize("cancel", ["off", "force_discharge", "charge_permission"])
async def test_operator_cancellation_survives_immediate_reenable_and_restart(restart_hass, cancel):
    states = {GX: ("20", {"unit_of_measurement": "%"}), SOC: ("19", {})}
    async with restart_hass(
        0, 0, "5", pricing={"gx_minimum_soc_entity": GX}, extra_states=states,
    ) as (hass, coord):
        hass.states.async_set(SOC, "18")
        await select_mode(hass, "manual")
        await coord.async_refresh()
        hass.states.async_set(SOC, "19")
        await coord.async_refresh()
        assert float(hass.states.get(RAM).state) == 3000
        # Both operator edits can finish before the next debounced control tick.
        if cancel == "charge_permission":
            permission = {"entity_id": "switch.victron_charge_control_charge_allowed"}
            await hass.services.async_call("switch", "turn_off", permission, blocking=True)
            await hass.services.async_call("switch", "turn_on", permission, blocking=True)
        else:
            await select_mode(hass, cancel)
            await select_mode(hass, "manual")

    async with restart_hass(0, 0, "5", extra_states=states) as (hass, coord):
        status = hass.states.get(ACTION)
        assert status.state == "idle"
        assert status.attributes["soc_recovery_target"] is None
        assert status.attributes["soc_recovery_pause_reason"] is None
        assert float(hass.states.get(RAM).state) == 0
        hass.states.async_set(SOC, "18")
        await coord.async_refresh()
        assert hass.states.get(ACTION).attributes["soc_recovery_target"] == 21
        assert float(hass.states.get(RAM).state) == 3000


async def test_offset_edit_reloads_unfinished_recovery_at_the_new_target(restart_hass):
    async with restart_hass(
        0, 0, "5", pricing={"gx_minimum_soc_entity": GX},
        extra_states={GX: ("20", {"unit_of_measurement": "%"}), SOC: ("18", {})},
    ) as (hass, coord):
        await select_mode(hass, "manual")
        await coord.async_refresh()
        hass.states.async_set(SOC, "20")
        await coord.async_refresh()
        entry = coord.config_entry
        for offset, target, watts in ((4, 24, 3000), (0, None, 0)):
            hass.config_entries.async_update_entry(
                entry, data={**entry.data, "soc_recovery_target_offset": offset},
            )
            await hass.config_entries.async_reload(entry.entry_id)
            await hass.async_block_till_done()
            coord = hass.data[DOMAIN][entry.entry_id]
            await coord.async_refresh()
            assert hass.states.get(ACTION).attributes["soc_recovery_target"] == target
            assert float(hass.states.get(RAM).state) == watts

        for soc, target, watts in ((19, None, 0), (18, 20, 3000), (20, None, 0)):
            hass.states.async_set(SOC, str(soc))
            await coord.async_refresh()
            assert hass.states.get(ACTION).attributes["soc_recovery_target"] == target
            assert float(hass.states.get(RAM).state) == watts


@pytest.mark.parametrize(("missing", "reason"), [
    (GX, "gx_minimum_unavailable"), (SOC, "battery_soc_unavailable"),
])
async def test_restart_waits_for_a_valid_measurement_before_resuming(restart_hass, missing, reason):
    states = {GX: ("20", {"unit_of_measurement": "%"}), SOC: ("19", {})}
    async with restart_hass(
        0, 0, "5", pricing={"gx_minimum_soc_entity": GX}, extra_states=states,
    ) as (hass, coord):
        hass.states.async_set(SOC, "18")
        await select_mode(hass, "manual")
        await coord.async_refresh()
        assert float(hass.states.get(RAM).state) == 3000
        if missing == GX:
            hass.states.async_remove(GX)
            await coord.async_refresh()
            assert hass.states.get(ACTION).attributes["soc_recovery_pause_reason"] == reason

    async with restart_hass(
        0, 0, "5", extra_states={**states, missing: ("unavailable", {})},
    ) as (hass, coord):
        status = hass.states.get(ACTION)
        assert status.state == "idle"
        assert status.attributes["mode"] == "manual"
        assert status.attributes["soc_recovery_pause_reason"] == reason
        assert status.attributes["soc_recovery_target"] == (21 if missing == SOC else None)
        assert float(hass.states.get(RAM).state) == 0
        hass.states.async_set(missing, *states[missing])
        await coord.async_refresh()
        status = hass.states.get(ACTION)
        assert status.state == "charge"
        assert status.attributes["soc_recovery_target"] == 21
        assert status.attributes["soc_recovery_pause_reason"] is None
        assert float(hass.states.get(RAM).state) == 3000


async def test_battery_outage_requires_watchdog_reenable_before_recovery_resumes(start_hass):
    async with start_hass(
        0, 0, "5", pricing={"gx_minimum_soc_entity": GX},
        extra_states={GX: ("20", {"unit_of_measurement": "%"}), SOC: ("18", {})},
    ) as (hass, coord):
        assert await async_setup_component(hass, "persistent_notification", {})
        await select_mode(hass, "manual")
        await coord.async_refresh()
        assert float(hass.states.get(RAM).state) == 3000
        for soc in ("unavailable", "19"):
            hass.states.async_set(SOC, soc)
            await coord.async_refresh()
            status = hass.states.get(ACTION)
            assert status.state == "idle"
            assert status.attributes["mode"] == "off"
            assert status.attributes["soc_recovery_pause_reason"] is None
            assert float(hass.states.get(RAM).state) == 0
        with pytest.raises(HomeAssistantError):
            await select_mode(hass, "manual")
        control = coord.config_entry.runtime_data.control
        await control.flush()
        assert control.release()
        await control.flush()
        await select_mode(hass, "manual")
        await coord.async_refresh()
        assert hass.states.get(ACTION).attributes["soc_recovery_target"] == 21
        assert float(hass.states.get(RAM).state) == 3000


@pytest.fixture
async def saved_max_soc_pause(restart_hass, request):
    """Stop recovery at 95% and shut down inside the upper hysteresis band."""
    states = {
        GX: ("97", {"unit_of_measurement": "%"}), SOC: ("94", {}),
        "sensor.surplus": ("2000", {"device_class": "power", "unit_of_measurement": "W"}),
    }
    async with restart_hass(
        0, 0, "5", pricing={"gx_minimum_soc_entity": GX, "solar_surplus_entity": "sensor.surplus"},
        extra_states=states,
    ) as (hass, coord):
        await select_mode(hass, "manual")
        for soc in ("92", "95", "94"):
            hass.states.async_set(SOC, soc)
            await coord.async_refresh()
        assert hass.states.get(ACTION).attributes["soc_recovery_paused_by_max_soc"] is True
        assert float(hass.states.get(RAM).state) == 0
        if getattr(request, "param", None) == "force_charge":
            await select_mode(hass, "force_charge")
    return states


async def reconfigure_gx(hass, coord, reference):
    entry = coord.config_entry
    binding = {**entry.data["binding"], "recovery": reference is not None}
    hass.config_entries.async_update_entry(entry, data={**entry.data, "binding": binding})
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    reloaded = hass.data[DOMAIN][entry.entry_id]
    assert reloaded is not coord
    await reloaded.async_refresh()
    return reloaded


@pytest.mark.parametrize("mode", ["force_charge", "manual"])
@pytest.mark.parametrize("read_fails", [False, True])
async def test_removing_gx_keeps_max_soc_protection_for_an_existing_charge_request(
    restart_hass, saved_max_soc_pause, plan_read_error, monkeypatch, mode, read_fails,
):
    start = now = schedule_test_start(monkeypatch)
    monkeypatch.setattr(dt_util, "now", lambda time_zone=None: now)
    async with restart_hass(0, 0, "5", extra_states=saved_max_soc_pause) as (hass, coord):
        if mode == "manual":
            await hass.services.async_call(DOMAIN, "set_hour_action", {
                "hour": now.hour, "action": "charge",
            }, blocking=True)
        else:
            await select_mode(hass, mode)
        await coord.async_refresh()
        await hass.async_block_till_done()
        assert float(hass.states.get(RAM).state) == 0

        if read_fails:
            plan_read_error.set()
        reloaded = await reconfigure_gx(hass, coord, None)
        assert hass.states.get(ACTION).attributes["soc_recovery_target"] is None
        assert float(hass.states.get(RAM).state) == 0
        if read_fails:
            await retry_plan_read(hass, reloaded, plan_read_error)
            assert float(hass.states.get(RAM).state) == 0

    async with restart_hass(0, 0, "5", extra_states=saved_max_soc_pause) as (hass, coord):
        for seconds, soc, action, watts in (
            (0, "94", "idle", 0), (1, "93", "idle", 0), (2, "92.9", "idle", 0),
            (31, "94", "idle", 0), (32, "94", "charge", 3000),
        ):
            now = start + timedelta(seconds=seconds)
            hass.states.async_set(SOC, soc)
            await coord.async_refresh()
            status = hass.states.get(ACTION)
            assert status.attributes["soc_recovery_target"] is None
            assert status.state == action
            assert float(hass.states.get(RAM).state) == watts


async def test_readding_gx_inside_the_band_preserves_the_stop_and_leaves_recovery_cancelled(
    restart_hass, saved_max_soc_pause,
):
    states = {**saved_max_soc_pause, GX: ("95", {"unit_of_measurement": "%"})}
    async with restart_hass(0, 0, "5", extra_states=states) as (hass, coord):
        assert hass.states.get(ACTION).attributes["soc_recovery_target"] == 95
        coord = await reconfigure_gx(hass, coord, None)
        coord = await reconfigure_gx(hass, coord, GX)
        # 94% is between the GX recovery trigger and target as well as inside the Max SOC band.
        assert hass.states.get(ACTION).attributes["soc_recovery_target"] is None
        await select_mode(hass, "force_charge")
        await coord.async_refresh()
        assert hass.states.get(ACTION).state == "idle"
        assert float(hass.states.get(RAM).state) == 0


async def test_off_reports_uncommitted_recovery_cancellation_through_gx_reconfiguration(
    restart_hass, plan_read_error,
):
    states = {GX: ("20", {"unit_of_measurement": "%"}), SOC: ("19", {})}
    async with restart_hass(
        0, 0, "5", pricing={CONF_GX_MINIMUM_SOC_ENTITY: GX}, extra_states=states,
    ) as (hass, coord):
        hass.states.async_set(SOC, "18")
        await select_mode(hass, "manual")
        await coord.async_refresh()
        hass.states.async_set(SOC, "19")
        await coord.async_refresh()
        await hass.async_block_till_done()
        assert float(hass.states.get(RAM).state) == 3000
        plan_read_error.set()
        coord = await reconfigure_gx(hass, coord, None)
        with pytest.raises(HomeAssistantError, match="persist SOC recovery cancellation"):
            await select_mode(hass, "off")
        with pytest.raises(HomeAssistantError, match="Charge plan unavailable"):
            await select_mode(hass, "manual")
        coord = await reconfigure_gx(hass, coord, GX)
        assert float(hass.states.get(RAM).state) == 0
        # Retry the reported cancellation before allowing the Store read to finish.
        with pytest.raises(HomeAssistantError, match="persist SOC recovery cancellation"):
            await select_mode(hass, "off")
        await retry_plan_read(hass, coord, plan_read_error)
        await select_mode(hass, "manual")
        await coord.async_refresh()
        assert hass.states.get(ACTION).attributes["soc_recovery_target"] is None
        assert float(hass.states.get(RAM).state) == 0


async def remove_gx_with_unreadable_charge_plan(hass, coord, plan_read_error, action="charge"):
    await hass.services.async_call(DOMAIN, "set_hour_action", {
        "hour": dt_util.now().hour, "action": action,
    }, blocking=True)
    await coord.async_refresh()
    await hass.async_block_till_done()
    plan_read_error.set()
    return await reconfigure_gx(hass, coord, None)


async def test_restoring_a_charge_slot_after_gx_removal_confirms_the_newly_available_demand(
    restart_hass, saved_max_soc_pause, plan_read_error, monkeypatch,
):
    start = now = schedule_test_start(monkeypatch)
    monkeypatch.setattr(dt_util, "now", lambda time_zone=None: now)
    async with restart_hass(0, 0, "5", extra_states=saved_max_soc_pause) as (hass, coord):
        coord = await remove_gx_with_unreadable_charge_plan(hass, coord, plan_read_error)
        for seconds, soc in ((1, "92"), (2, "94")):
            now = start + timedelta(seconds=seconds)
            hass.states.async_set(SOC, soc)
            await coord.async_refresh()
            assert float(hass.states.get(RAM).state) == 0
        now = start + timedelta(seconds=3)
        await retry_plan_read(hass, coord, plan_read_error)
        assert hass.states.get(ACTION).state == "idle"
        assert float(hass.states.get(RAM).state) == 0
        for seconds, watts in ((32.9, 0), (33, 3000)):
            now = start + timedelta(seconds=seconds)
            await coord.async_refresh()
            assert float(hass.states.get(RAM).state) == watts


@pytest.mark.parametrize(("temporary", "temporary_watts", "saved", "saved_watts"), [
    ("pv_charge", -1000, "charge", 3000), ("charge", 3000, "pv_charge", -1000),
])
@pytest.mark.parametrize("observe_cutoff", [False, True])
async def test_restored_charge_source_confirms_independently_of_an_operator_selected_source(
    restart_hass, saved_max_soc_pause, plan_read_error, monkeypatch,
    temporary, temporary_watts, saved, saved_watts, observe_cutoff,
):
    start = now = schedule_test_start(monkeypatch)
    monkeypatch.setattr(dt_util, "now", lambda time_zone=None: now)
    async with restart_hass(0, 0, "5", extra_states=saved_max_soc_pause) as (hass, coord):
        await number(coord, "pv_charge_share").async_set_native_value(50)
        coord = await remove_gx_with_unreadable_charge_plan(hass, coord, plan_read_error, saved)
        if observe_cutoff:
            hass.states.async_set(SOC, "95")
            await coord.async_refresh()
        now = start + timedelta(seconds=1)
        hass.states.async_set(SOC, "92")
        await coord.async_refresh()
        now = start + timedelta(seconds=2)
        await hass.services.async_call(DOMAIN, "set_hour_action", {
            "hour": now.hour, "action": temporary,
        }, blocking=True)
        await coord.async_refresh()
        assert hass.states.get(ACTION).state == "idle"
        assert not coord.config_entry.runtime_data._client.writes
        now = start + timedelta(seconds=3)
        await retry_plan_read(hass, coord, plan_read_error)
        assert hass.states.get(ACTION).state == "idle"
        assert float(hass.states.get(RAM).state) == 0
        for seconds, action, watts in ((31, "idle", 0), (32.9, "idle", 0), (33, saved, saved_watts)):
            now = start + timedelta(seconds=seconds)
            await coord.async_refresh()
            assert hass.states.get(ACTION).state == action
            assert float(hass.states.get(RAM).state) == watts


@pytest.mark.parametrize(("slot", "charging_watts"), [("charge", 3000), ("pv_charge", -1000)])
@pytest.mark.parametrize("retry_fails", [False, True])
async def test_reapplied_charge_slot_confirms_from_latest_release_during_stalled_restore(
    restart_hass, saved_max_soc_pause, plan_read_error, monkeypatch, retry_fails, slot, charging_watts,
):
    start = now = schedule_test_start(monkeypatch)
    monkeypatch.setattr(dt_util, "now", lambda time_zone=None: now)
    async with restart_hass(0, 0, "5", extra_states=saved_max_soc_pause) as (hass, coord):
        await number(coord, "pv_charge_share").async_set_native_value(50)
        coord = await remove_gx_with_unreadable_charge_plan(hass, coord, plan_read_error, slot)
        await hass.services.async_call(DOMAIN, "set_hour_action", {
            "hour": now.hour, "action": slot,
        }, blocking=True)
        await coord.async_refresh()
        hass.states.async_set(SOC, "92")
        await coord.async_refresh()
        assert float(hass.states.get(RAM).state) == 0
        async with stalled_plan_retry(hass, coord, plan_read_error):
            for seconds, soc in ((28, "95"), (29, "92"), (29.5, "94")):
                now = start + timedelta(seconds=seconds)
                hass.states.async_set(SOC, soc)
            if retry_fails:
                plan_read_error.set()
            now = start + timedelta(seconds=30)
        assert float(hass.states.get(RAM).state) == 0
        for seconds, watts in ((58.9, 0), (59, 0 if retry_fails else charging_watts)):
            now = start + timedelta(seconds=seconds)
            await coord.async_refresh()
            assert float(hass.states.get(RAM).state) == watts
        plan_read_error.clear()


@pytest.mark.parametrize("edit_after_release", [False, True])
async def test_live_slot_edit_during_restore_only_confirms_a_charge_already_eligible(
    restart_hass, saved_max_soc_pause, plan_read_error, monkeypatch, edit_after_release,
):
    start = now = schedule_test_start(monkeypatch)
    monkeypatch.setattr(dt_util, "now", lambda time_zone=None: now)
    async with restart_hass(0, 0, "5", extra_states=saved_max_soc_pause) as (hass, coord):
        coord = await remove_gx_with_unreadable_charge_plan(hass, coord, plan_read_error)
        async with stalled_plan_retry(hass, coord, plan_read_error):
            now = start + timedelta(seconds=28)
            hass.states.async_set(SOC, "95")
            if edit_after_release:
                now = start + timedelta(seconds=29)
                hass.states.async_set(SOC, "92")
            await hass.services.async_call(DOMAIN, "set_hour_action", {
                "hour": now.hour, "action": "charge",
            }, blocking=True)
            if not edit_after_release:
                now = start + timedelta(seconds=29)
                hass.states.async_set(SOC, "92")
            now = start + timedelta(seconds=30)
        assert float(hass.states.get(RAM).state) == (3000 if edit_after_release else 0)
        now = start + timedelta(seconds=59)
        await coord.async_refresh()
        assert float(hass.states.get(RAM).state) == 3000


async def test_overlapping_pv_slot_confirms_after_restarting_with_a_released_max_soc_stop(
    restart_hass, saved_max_soc_pause, monkeypatch,
):
    start = now = schedule_test_start(monkeypatch)
    monkeypatch.setattr(dt_util, "now", lambda time_zone=None: now)
    async with restart_hass(0, 0, "5", extra_states=saved_max_soc_pause) as (hass, coord):
        await number(coord, "pv_charge_share").async_set_native_value(50)
        await hass.services.async_call(DOMAIN, "set_hour_action", {
            "hour": now.hour, "action": "pv_charge",
        }, blocking=True)
        hass.states.async_set(SOC, "92")
        await coord.async_refresh()
        assert float(hass.states.get(RAM).state) == 0
    now = start + timedelta(seconds=1)
    states = {**saved_max_soc_pause, GX: ("93", {"unit_of_measurement": "%"})}
    async with restart_hass(0, 0, "5", extra_states=states) as (hass, coord):
        for seconds, action, watts in ((1, "idle", 0), (30.9, "idle", 0), (31, "pv_charge", -1000)):
            now = start + timedelta(seconds=seconds)
            await coord.async_refresh()
            status = hass.states.get(ACTION)
            assert status.attributes["soc_recovery_target"] is None
            assert status.state == action
            assert float(hass.states.get(RAM).state) == watts


@pytest.mark.parametrize("during_restart", ["waiting", "gx_outage", "operator_confirmed_charge"])
async def test_recovery_completion_during_a_max_soc_restart_confirms_the_existing_pv_slot(
    restart_hass, saved_max_soc_pause, monkeypatch, during_restart,
):
    start = now = schedule_test_start(monkeypatch)
    monkeypatch.setattr(dt_util, "now", lambda time_zone=None: now)
    async with restart_hass(0, 0, "5", extra_states=saved_max_soc_pause) as (hass, coord):
        await hass.services.async_call(DOMAIN, "set_hour_action", {
            "hour": now.hour, "action": "pv_charge",
        }, blocking=True)
        assert float(hass.states.get(RAM).state) == 0

    states = {**saved_max_soc_pause, SOC: ("92", {}), GX: ("92.5", {"unit_of_measurement": "%"})}
    async with restart_hass(0, 0, "5", extra_states=states) as (hass, coord):
        await number(coord, "pv_charge_share").async_set_native_value(50)
        assert hass.states.get(ACTION).attributes["soc_recovery_target"] == 93.5
        assert float(hass.states.get(RAM).state) == 0
        now = start + timedelta(seconds=0.5)
        if during_restart == "gx_outage":
            hass.states.async_remove(GX)
            await coord.async_refresh()
            assert hass.states.get(ACTION).attributes["soc_recovery_pause_reason"] == "gx_minimum_unavailable"
        elif during_restart == "operator_confirmed_charge":
            await select_mode(hass, "force_charge")
            await coord.async_refresh()
            assert float(hass.states.get(RAM).state) == 3000
            await select_mode(hass, "manual")
            await coord.async_refresh()
            assert float(hass.states.get(RAM).state) == 3000
        now = start + timedelta(seconds=1)
        hass.states.async_set(SOC, "93.5")
        if during_restart == "gx_outage":
            hass.states.async_set(GX, *states[GX])
        for seconds, action, watts in ((1, "idle", 0), (30.9, "idle", 0), (31, "pv_charge", -1000)):
            now = start + timedelta(seconds=seconds)
            await coord.async_refresh()
            status = hass.states.get(ACTION)
            assert status.attributes["soc_recovery_target"] is None
            assert status.state == action
            assert float(hass.states.get(RAM).state) == watts


@pytest.mark.parametrize(("source", "watts", "gx_minimum", "intermediate", "interrupted"), [
    ("charge", 3000, "97", "91", True), ("pv_charge", -1000, "91", "97", True),
    ("charge", 3000, "97", "96", False), ("pv_charge", -1000, "91", "90", False),
])
@pytest.mark.parametrize(("interrupt_at", "return_at", "callback_delay", "finish_write_at", "resumes_at"), [
    (1, 10, 0, None, 40), (1, 10, 0, 11, 40), (1, 10, 0, 35, 40),
    (29.9, 35, 0, 36, 65), (29.9, 35, 0.15, 36, 65), (30, 35, 0.15, 36, None),
], ids=["individual", "batched", "late_batch", "prompt_before_deadline", "delayed_before_deadline", "at_deadline"])
async def test_max_soc_restart_requires_uninterrupted_demand_across_control_ticks(
    restart_hass, saved_max_soc_pause, monkeypatch, source, watts, gx_minimum, intermediate, interrupted,
    interrupt_at, return_at, callback_delay, finish_write_at, resumes_at,
):
    monkeypatch.setattr(dt_util, "DEFAULT_TIME_ZONE", ZoneInfo("Asia/Kolkata"))
    start = now = schedule_test_start(monkeypatch)
    monkeypatch.setattr(dt_util, "now", lambda time_zone=None: now.astimezone(time_zone) if time_zone else now)
    percent = {"unit_of_measurement": "%"}
    async with restart_hass(0, 0, "5", extra_states=saved_max_soc_pause) as (hass, coord):
        await number(coord, "pv_charge_share").async_set_native_value(50)
        pv_slot = {"hour": now.hour, "action": "pv_charge"}
        if source == "charge":
            await hass.services.async_call(DOMAIN, "set_hour_action", pv_slot, blocking=True)
        hass.states.async_set(GX, gx_minimum, percent)
        hass.states.async_set(SOC, "92")
        await coord.async_refresh()
        assert float(hass.states.get(RAM).state) == 0

        now = start + timedelta(seconds=0.5)
        if source == "charge":
            await select_mode(hass, "force_charge")
            await coord.async_refresh()
            await select_mode(hass, "manual")
        else:
            await hass.services.async_call(DOMAIN, "set_hour_action", pv_slot, blocking=True)
        await coord.async_refresh()
        assert hass.states.get(ACTION).state == source
        assert float(hass.states.get(RAM).state) == watts

        readings = ((interrupt_at, intermediate), (return_at, gx_minimum))
        if finish_write_at is None:
            for seconds, value in readings:
                now = start + timedelta(seconds=seconds)
                hass.states.async_set(GX, value, percent)
                await coord.async_refresh()
                assert float(hass.states.get(RAM).state) == (0 if interrupted else watts)
        else:
            # GX reports are consumed at receipt, independently of the HA refresh.
            client = coord.config_entry.runtime_data._client
            client.defer.add("permanent")
            hass.states.async_set(PERMANENT, "25")
            await coord.async_refresh()
            for seconds, value in readings:
                now = start + timedelta(seconds=seconds)
                hass.states.async_set(GX, value, percent)
                now += timedelta(seconds=callback_delay)
                await asyncio.sleep(0)
            now = start + timedelta(seconds=finish_write_at)
            client.defer.clear()
            hass.states.async_set(PERMANENT, "0")
            await coord.async_refresh()

        first_check = finish_write_at or return_at
        for seconds in (first_check, return_at + 29.9, return_at + 30):
            if seconds != first_check:  # Inspect the completed control tick before requesting another one.
                now = start + timedelta(seconds=seconds)
                await coord.async_refresh()
            waiting = interrupted and resumes_at is not None and seconds < resumes_at
            assert hass.states.get(ACTION).state == ("idle" if waiting else source)
            assert float(hass.states.get(RAM).state) == (0 if waiting else watts)


@pytest.mark.parametrize(("slot", "charging_watts"), [("charge", 3000), ("pv_charge", -1000)])
async def test_established_charge_slots_observe_cutoffs_between_control_ticks(
    restart_hass, saved_max_soc_pause, monkeypatch, slot, charging_watts,
):
    start = now = schedule_test_start(monkeypatch)
    monkeypatch.setattr(dt_util, "now", lambda time_zone=None: now)
    async with restart_hass(0, 0, "5", extra_states=saved_max_soc_pause) as (hass, coord):
        await number(coord, "pv_charge_share").async_set_native_value(50)
        await hass.services.async_call(DOMAIN, "set_hour_action", {
            "hour": now.hour, "action": slot,
        }, blocking=True)
        await coord.async_refresh()
        await hass.async_block_till_done()
        coord = await reconfigure_gx(hass, coord, None)
        assert coord.data.charge_hours or coord.data.pv_charge_hours
        hass.states.async_set(SOC, "92")
        await coord.async_refresh()
        assert float(hass.states.get(RAM).state) == 0
        # Both crossings occur before the next debounced control tick.
        for seconds, soc in ((28, "95"), (29, "92"), (29.5, "94")):
            now = start + timedelta(seconds=seconds)
            hass.states.async_set(SOC, soc)
        for seconds, watts in ((30, 0), (58.9, 0), (59, charging_watts)):
            now = start + timedelta(seconds=seconds)
            await coord.async_refresh()
            assert float(hass.states.get(RAM).state) == watts


@pytest.mark.parametrize(("slot", "watts"), [("charge", 3000), ("pv_charge", -1000)])
@pytest.mark.parametrize("delayed_read", [False, True])
async def test_live_and_restored_charge_slots_start_immediately_without_a_max_soc_stop(
    restart_hass, plan_read_error, monkeypatch, slot, watts, delayed_read,
):
    now = schedule_test_start(monkeypatch)
    monkeypatch.setattr(dt_util, "now", lambda time_zone=None: now)
    states = {"sensor.surplus": ("2000", {"device_class": "power", "unit_of_measurement": "W"})}
    async with restart_hass(
        0, 0, "5", pricing={"solar_surplus_entity": "sensor.surplus"}, extra_states=states,
    ) as (hass, coord):
        await select_mode(hass, "manual")
        await number(coord, "pv_charge_share").async_set_native_value(50)
        await hass.services.async_call(DOMAIN, "set_hour_action", {"hour": now.hour, "action": slot}, blocking=True)
        await coord.async_refresh()
        assert float(hass.states.get(RAM).state) == watts
    if delayed_read:
        plan_read_error.set()
    async with restart_hass(0, 0, "5", extra_states=states) as (hass, coord):
        if delayed_read:
            await retry_plan_read(hass, coord, plan_read_error)
        assert hass.states.get(ACTION).state == slot
        assert float(hass.states.get(RAM).state) == watts


@pytest.mark.parametrize("read_fails", [False, True])
async def test_restored_recovery_preserves_upper_soc_hysteresis(
    restart_hass, saved_max_soc_pause, plan_read_error, read_fails, monkeypatch,
):
    if read_fails:
        plan_read_error.set()
    async with restart_hass(0, 0, "5", extra_states=saved_max_soc_pause) as (hass, coord):
        if read_fails:
            status = hass.states.get(ACTION)
            assert status.state == "idle"
            assert status.attributes["soc_recovery_target"] is None
            assert float(hass.states.get(RAM).state) == 0
            await retry_plan_read(hass, coord, plan_read_error)
        status = hass.states.get(ACTION)
        assert status.state == "idle"
        assert status.attributes["soc_recovery_target"] == 95
        assert status.attributes["soc_recovery_paused_by_max_soc"] is True
        assert float(hass.states.get(RAM).state) == 0
        start = schedule_test_start(monkeypatch)
        with patch.object(dt_util, "now", return_value=start) as now:
            for seconds, soc, paused, action, watts in (
                (0, "93", True, "idle", 0), (1, "92", False, "idle", 0),
                (30, "92", False, "idle", 0), (31, "92", False, "charge", 3000),
            ):
                now.return_value = start + timedelta(seconds=seconds)
                hass.states.async_set(SOC, soc)
                await coord.async_refresh()
                status = hass.states.get(ACTION)
                assert status.state == action
                assert status.attributes["soc_recovery_target"] == 95
                assert status.attributes["soc_recovery_paused_by_max_soc"] is paused
                assert float(hass.states.get(RAM).state) == watts


@pytest.mark.parametrize("startup", ["normal", "second_restart", "permanent_setpoint_unavailable"])
async def test_first_soc_below_restored_max_soc_pause_waits_for_confirmation(
    restart_hass, saved_max_soc_pause, monkeypatch, startup,
):
    initial = schedule_test_start(monkeypatch)
    now = initial
    monkeypatch.setattr(dt_util, "now", lambda time_zone=None: now)
    states = {**saved_max_soc_pause, SOC: ("92", {})}
    if startup == "second_restart":
        async with restart_hass(0, 0, "5", extra_states=states) as (hass, _):
            assert hass.states.get(ACTION).state == "idle"
            assert float(hass.states.get(RAM).state) == 0
        states[SOC] = ("94", {})  # The observed release remains valid inside the band.
        initial = now = initial + timedelta(seconds=1)
    if startup == "permanent_setpoint_unavailable":
        states["number.grid_setpoint"] = ("unavailable", {})
    async with restart_hass(0, 0, "5", extra_states=states) as (hass, coord):
        for seconds, action, watts in ((0, "idle", 0), (29, "idle", 0), (30, "charge", 3000)):
            now = initial + timedelta(seconds=seconds)
            if startup == "permanent_setpoint_unavailable" and seconds == 29:
                hass.states.async_set("number.grid_setpoint", "0")
            await coord.async_refresh()
            status = hass.states.get(ACTION)
            assert status.state == action
            assert float(hass.states.get(RAM).state) == watts
            assert status.attributes["soc_recovery_target"] == 95
            assert status.attributes["soc_recovery_paused_by_max_soc"] is False


@pytest.mark.parametrize("slot", ["charge", "discharge", "pv_charge"])
async def test_unknown_checkpoint_keeps_schedule_edits_at_idle(
    restart_hass, saved_max_soc_pause, plan_read_error, slot,
):
    plan_read_error.set()
    async with restart_hass(0, 0, "5", extra_states=saved_max_soc_pause) as (hass, coord):
        await hass.services.async_call("victron_charge_control", "set_hour_action", {
            "hour": dt_util.now().hour, "action": slot,
        }, blocking=True)
        await coord.async_refresh()
        assert hass.states.get(ACTION).state == "idle"
        assert float(hass.states.get(RAM).state) == 0
        plan_read_error.clear()


@pytest.mark.parametrize(("idle", "limit", "bounded_idle"), [
    (300, "max_grid_setpoint", 100), (-300, "min_grid_setpoint", -100),
])
@pytest.mark.parametrize("permanent_write_fails", [False, True])
async def test_unknown_checkpoint_keeps_idle_inside_active_setpoint_limits(
    restart_hass, plan_read_error, idle, limit, bounded_idle, permanent_write_fails,
):
    plan_read_error.set()
    async with restart_hass(
        0, 0, "5", pricing={"gx_minimum_soc_entity": GX},
        extra_states={GX: ("20", {"unit_of_measurement": "%"})},
    ) as (hass, coord):
        client = coord.config_entry.runtime_data._client
        if permanent_write_fails:
            client.fail.add("permanent")
        await number(coord, "idle_setpoint").async_set_native_value(idle)
        await number(coord, limit).async_set_native_value(bounded_idle)
        with pytest.raises(HomeAssistantError, match="Charge plan unavailable"):
            await select_mode(hass, "manual")
        await coord.async_refresh()
        assert hass.states.get(ACTION).state == "idle"
        assert client.writes == []


@pytest.mark.parametrize("missing", [(GX,), (GX, "number.grid_setpoint"), (GX, SOC, "number.grid_setpoint")])
@pytest.mark.parametrize("ready_at", [1, 45])
async def test_restored_max_soc_pause_confirms_charge_after_startup_inputs_arrive(
    restart_hass, saved_max_soc_pause, monkeypatch, missing, ready_at,
):
    states = {**saved_max_soc_pause, SOC: ("92", {}), "number.grid_setpoint": ("0", {})}
    boot = now = schedule_test_start(monkeypatch)
    monkeypatch.setattr(dt_util, "now", lambda time_zone=None: now)
    async with restart_hass(
        0, 0, "5", extra_states={**states, **dict.fromkeys(missing, ("unavailable", {}))},
    ) as (hass, coord):
        assert float(hass.states.get(RAM).state) == 0
        for seconds, expected_watts in ((ready_at, 0), (ready_at + 29, 0), (ready_at + 30, 3000)):
            now = boot + timedelta(seconds=seconds)
            if seconds == ready_at:
                for entity_id in missing:
                    hass.states.async_set(entity_id, *states[entity_id])
            await coord.async_refresh()
            status = hass.states.get(ACTION)
            assert status.attributes["soc_recovery_target"] == 95
            assert float(hass.states.get(RAM).state) == expected_watts
            assert status.state == ("charge" if expected_watts else "idle")


@pytest.mark.parametrize("reached_max_while_unreadable", [False, True])
@pytest.mark.parametrize("soc_at_retry", ["94", "92"])
async def test_active_checkpoint_retry_respects_upper_soc_samples_during_storage_outage(
    restart_hass, plan_read_error, reached_max_while_unreadable, soc_at_retry,
):
    states = {GX: ("97", {"unit_of_measurement": "%"}), SOC: ("94", {})}
    async with restart_hass(
        0, 0, "5", pricing={"gx_minimum_soc_entity": GX}, extra_states=states,
    ) as (hass, coord):
        await select_mode(hass, "manual")
        await coord.async_refresh()
        assert float(hass.states.get(RAM).state) == 3000

    plan_read_error.set()
    async with restart_hass(0, 0, "5", extra_states=states) as (hass, coord):
        if reached_max_while_unreadable:
            hass.states.async_set(SOC, "95")
            await coord.async_refresh()
        hass.states.async_set(SOC, soc_at_retry)
        await coord.async_refresh()
        assert float(hass.states.get(RAM).state) == 0
        await retry_plan_read(hass, coord, plan_read_error)
        status = hass.states.get(ACTION)
        assert status.attributes["soc_recovery_target"] == 95
        assert status.attributes["soc_recovery_paused_by_max_soc"] is (
            reached_max_while_unreadable and soc_at_retry == "94"
        )
        assert float(hass.states.get(RAM).state) == (0 if reached_max_while_unreadable else 3000)


async def test_cancellation_before_successful_restore_clears_intent_and_keeps_max_soc_protection(
    restart_hass, saved_max_soc_pause, plan_read_error,
):
    states = {**saved_max_soc_pause, GX: ("95", {"unit_of_measurement": "%"})}
    plan_read_error.set()
    async with restart_hass(0, 0, "5", extra_states=states) as (hass, coord):
        with pytest.raises(HomeAssistantError, match="Charge plan unavailable"):
            await select_mode(hass, "force_charge")
        await coord.async_refresh()
        assert hass.states.get(ACTION).state == "idle"
        assert float(hass.states.get(RAM).state) == 0
        with pytest.raises(HomeAssistantError, match="persist SOC recovery cancellation"):
            await select_mode(hass, "off")
        with pytest.raises(HomeAssistantError, match="Charge plan unavailable"):
            await select_mode(hass, "manual")
        await coord.async_refresh()
        await retry_plan_read(hass, coord, plan_read_error)
        assert hass.states.get(ACTION).attributes["soc_recovery_target"] is None
        await select_mode(hass, "force_charge")
        await coord.async_refresh()
        assert hass.states.get(ACTION).state == "idle"
        assert float(hass.states.get(RAM).state) == 0
        await select_mode(hass, "manual")

    async with restart_hass(0, 0, "5", extra_states=states) as (hass, _):
        assert hass.states.get(ACTION).attributes["soc_recovery_target"] is None
        assert float(hass.states.get(RAM).state) == 0


async def test_shutdown_only_store_retry_persists_a_max_soc_stop_seen_since_boot(
    restart_hass, plan_read_error,
):
    states = {GX: ("97", {"unit_of_measurement": "%"}), SOC: ("94", {})}
    async with restart_hass(
        0, 0, "5", pricing={"gx_minimum_soc_entity": GX}, extra_states=states,
    ) as (hass, coord):
        await select_mode(hass, "manual")
        await coord.async_refresh()
        assert float(hass.states.get(RAM).state) == 3000
    plan_read_error.set()
    async with restart_hass(0, 0, "5", extra_states=states) as (hass, coord):
        for soc in ("95", "94"):
            hass.states.async_set(SOC, soc)
            await coord.async_refresh()
        plan_read_error.clear()

    async with restart_hass(0, 0, "5", extra_states=states) as (hass, _):
        assert hass.states.get(ACTION).attributes["soc_recovery_paused_by_max_soc"] is True
        assert float(hass.states.get(RAM).state) == 0


async def test_shutdown_persists_an_upper_cutoff_seen_between_control_ticks(restart_hass):
    states = {GX: ("97", {"unit_of_measurement": "%"}), SOC: ("94", {})}
    async with restart_hass(
        0, 0, "5", pricing={CONF_GX_MINIMUM_SOC_ENTITY: GX}, extra_states=states,
    ) as (hass, coord):
        await select_mode(hass, "manual")
        await coord.async_refresh()
        await hass.async_block_till_done()
        assert float(hass.states.get(RAM).state) == 3000
        hass.states.async_set(SOC, "95")
        hass.states.async_set(SOC, "94")
        await coord.async_shutdown()
    async with restart_hass(0, 0, "5", extra_states=states) as (hass, _):
        assert hass.states.get(ACTION).attributes["soc_recovery_paused_by_max_soc"] is True
        assert float(hass.states.get(RAM).state) == 0


@pytest.mark.parametrize("saved_max_soc_pause", ["manual", "force_charge"], indirect=True)
@pytest.mark.parametrize("retry_at", [10, 40])
async def test_storage_retry_keeps_max_soc_release_and_its_confirmation_back_inside_the_band(
    restart_hass, saved_max_soc_pause, plan_read_error, monkeypatch, retry_at,
):
    boot = now = schedule_test_start(monkeypatch)
    monkeypatch.setattr(dt_util, "now", lambda time_zone=None: now)
    plan_read_error.set()
    async with restart_hass(0, 0, "5", extra_states=saved_max_soc_pause) as (hass, coord):
        for seconds, soc in ((0, "95"), (1, "92"), (retry_at - 1, "92"), (retry_at, "94")):
            now = boot + timedelta(seconds=seconds)
            hass.states.async_set(SOC, soc)
            await coord.async_refresh()
            watts = 0  # No dispatch before a successful Store retry.
            assert float(hass.states.get(RAM).state) == watts
        await retry_plan_read(hass, coord, plan_read_error)
        if retry_at < 31:
            now = boot + timedelta(seconds=30)
            await coord.async_refresh()
            assert float(hass.states.get(RAM).state) == 0
            now = boot + timedelta(seconds=31)
            await coord.async_refresh()
        assert float(hass.states.get(RAM).state) == 3000
        assert hass.states.get(ACTION).state == "charge"


@pytest.mark.parametrize("final_write_fails", [False, True])
async def test_stopping_cancellation_reports_buffered_write_and_survives_successful_final_write(
    restart_hass, monkeypatch, final_write_fails,
):
    states = {GX: ("20", {"unit_of_measurement": "%"}), SOC: ("18", {})}
    async with restart_hass(
        0, 0, "5", pricing={"gx_minimum_soc_entity": GX}, extra_states=states,
    ) as (hass, coord):
        await select_mode(hass, "manual")
        await coord.async_refresh()
        await hass.async_block_till_done()
        path = Path(coord._store.path)
        assert json.loads(path.read_text())["data"]["soc_recovery"] == "active"
        errors, writes = [], []
        write = coord._store._async_write_data

        async def final_write(data):
            writes.append(hass.state)
            if final_write_fails:
                raise WriteError("Disk full")
            await write(data)

        async def cancel(_event):
            try:
                await select_mode(hass, "off")
            except HomeAssistantError as err:
                errors.append(str(err))

        monkeypatch.setattr(coord._store, "_async_write_data", final_write)
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, cancel)
        await hass.async_stop(force=True)
        assert errors == ["Could not persist SOC recovery cancellation"]
        assert writes and all(state is CoreState.final_write for state in writes)
        assert json.loads(path.read_text())["data"].get("soc_recovery") == (
            "active" if final_write_fails else None
        )


async def test_storage_retry_honors_max_soc_confirmation_for_a_regular_charge_slot(
    restart_hass, plan_read_error, monkeypatch,
):
    states = {GX: ("20", {"unit_of_measurement": "%"}), SOC: ("94", {})}
    boot = now = schedule_test_start(monkeypatch)
    monkeypatch.setattr(dt_util, "now", lambda time_zone=None: now)
    async with restart_hass(
        0, 0, "5", pricing={"gx_minimum_soc_entity": GX}, extra_states=states,
    ) as (hass, coord):
        await select_mode(hass, "manual")
        await hass.services.async_call("victron_charge_control", "set_hour_action", {
            "hour": now.hour, "action": "charge",
        }, blocking=True)
        await coord.async_refresh()
        assert float(hass.states.get(RAM).state) == 3000
    plan_read_error.set()
    async with restart_hass(0, 0, "5", extra_states=states) as (hass, coord):
        for seconds, soc in ((0, "95"), (1, "92"), (2, "94")):
            now = boot + timedelta(seconds=seconds)
            hass.states.async_set(SOC, soc)
            await coord.async_refresh()
            assert float(hass.states.get(RAM).state) == 0
        await retry_plan_read(hass, coord, plan_read_error)
        assert hass.states.get(ACTION).attributes["soc_recovery_target"] is None
        assert float(hass.states.get(RAM).state) == 0
        now = boot + timedelta(seconds=32)
        await coord.async_refresh()
        assert float(hass.states.get(RAM).state) == 3000


@pytest.mark.parametrize(("initial_soc", "events", "recovers"), [
    ("18", ("21", "19"), False),
    ("18", ("21", "18", "19"), True),
    ("19", ("18", "19"), True),
    ("18", ("21", "18", "19", "cancel"), False),
    ("19", ("cancel", "18", "19"), False),
])
async def test_storage_retry_applies_completion_start_and_cancellation_in_observed_order(
    restart_hass, plan_read_error, initial_soc, events, recovers,
):
    states = {GX: ("20", {"unit_of_measurement": "%"}), SOC: ("19", {})}
    async with restart_hass(
        0, 0, "5", pricing={"gx_minimum_soc_entity": GX},
        extra_states={**states, SOC: (initial_soc, {})},
    ) as (hass, coord):
        await select_mode(hass, "manual")
        await coord.async_refresh()
        assert float(hass.states.get(RAM).state) == (3000 if initial_soc == "18" else 0)
    plan_read_error.set()
    async with restart_hass(0, 0, "5", extra_states=states) as (hass, coord):
        for event in events:
            if event == "cancel":
                with pytest.raises(HomeAssistantError, match="persist SOC recovery cancellation"):
                    await select_mode(hass, "off")
                with pytest.raises(HomeAssistantError, match="Charge plan unavailable"):
                    await select_mode(hass, "manual")
            else:
                hass.states.async_set(SOC, event)
            await coord.async_refresh()
            assert float(hass.states.get(RAM).state) == 0
        await retry_plan_read(hass, coord, plan_read_error)
        if "cancel" in events:
            assert hass.states.get(ACTION).attributes["mode"] == "off"
            await select_mode(hass, "manual")
            await coord.async_refresh()
        assert hass.states.get(ACTION).attributes["soc_recovery_target"] == (21 if recovers else None)
        assert float(hass.states.get(RAM).state) == (3000 if recovers else 0)

    async with restart_hass(0, 0, "5", extra_states=states) as (hass, _):
        assert float(hass.states.get(RAM).state) == (3000 if recovers else 0)


@pytest.mark.parametrize(("events", "recovers"), [
    ("completion", False), ("cancel", False), ("cancel_then_new_start", True),
])
async def test_store_read_merges_interleaved_measurements_and_operator_edits(
    restart_hass, plan_read_error, events, recovers,
):
    states = {GX: ("20", {"unit_of_measurement": "%"}), SOC: ("19", {})}
    async with restart_hass(
        0, 0, "5", pricing={"gx_minimum_soc_entity": GX}, extra_states={**states, SOC: ("18", {})},
    ) as (hass, coord):
        await select_mode(hass, "manual")
        await coord.async_refresh()
        assert float(hass.states.get(RAM).state) == 3000
    plan_read_error.set()
    async with restart_hass(0, 0, "5", extra_states=states) as (hass, coord):
        async with stalled_plan_retry(hass, coord, plan_read_error):
            if events == "completion":
                hass.states.async_set(SOC, "21")
            else:
                permission = {"entity_id": "switch.victron_charge_control_charge_allowed"}
                with pytest.raises(HomeAssistantError, match="persist SOC recovery cancellation"):
                    await hass.services.async_call("switch", "turn_off", permission, blocking=True)
                if events == "cancel_then_new_start":
                    hass.states.async_set(SOC, "18")
                await hass.services.async_call("switch", "turn_on", permission, blocking=True)
            hass.states.async_set(SOC, "19")
        assert hass.states.get(ACTION).attributes["soc_recovery_target"] == (21 if recovers else None)
        assert float(hass.states.get(RAM).state) == (3000 if recovers else 0)


@pytest.mark.parametrize(("peak_soc", "restart_at"), [("95", 59), ("94.9", 30)])
@pytest.mark.parametrize("retry_fails", [False, True])
@pytest.mark.parametrize("saved_max_soc_pause", ["force_charge"], indirect=True)
async def test_force_charge_confirms_from_latest_release_during_a_stalled_store_retry(
    restart_hass, saved_max_soc_pause, plan_read_error, monkeypatch, peak_soc, restart_at, retry_fails,
):
    start = now = schedule_test_start(monkeypatch)
    monkeypatch.setattr(dt_util, "now", lambda time_zone=None: now)
    plan_read_error.set()
    async with restart_hass(0, 0, "5", extra_states=saved_max_soc_pause) as (hass, coord):
        await coord.async_refresh()
        hass.states.async_set(SOC, "92")
        await coord.async_refresh()
        assert float(hass.states.get(RAM).state) == 0

        async with stalled_plan_retry(hass, coord, plan_read_error):
            for seconds, soc in ((28, peak_soc), (28.5, "93"), (29, "92"), (29.5, "94")):
                now = start + timedelta(seconds=seconds)
                hass.states.async_set(SOC, soc)
            if retry_fails:
                plan_read_error.set()
            now = start + timedelta(seconds=30)
        for seconds in (30, 58.9, 59):
            now = start + timedelta(seconds=seconds)
            if seconds != 30:  # The Store retry just completed the control tick at 30.
                await coord.async_refresh()
            assert hass.states.get(ACTION).state == ("charge" if seconds >= restart_at and not retry_fails else "idle")
            assert float(hass.states.get(RAM).state) == (3000 if seconds >= restart_at and not retry_fails else 0)
        plan_read_error.clear()


@pytest.mark.parametrize("retry_before_control_tick", [False, True])
@pytest.mark.parametrize("saved_max_soc_pause", ["force_charge"], indirect=True)
async def test_force_charge_obeys_max_soc_reports_between_control_ticks_during_restore(
    restart_hass, saved_max_soc_pause, plan_read_error, monkeypatch, retry_before_control_tick,
):
    boot = now = schedule_test_start(monkeypatch)
    monkeypatch.setattr(dt_util, "now", lambda time_zone=None: now)
    plan_read_error.set()
    async with restart_hass(0, 0, "5", extra_states=saved_max_soc_pause) as (hass, coord):
        hass.states.async_set(SOC, "92")
        await coord.async_refresh()
        now = boot + timedelta(seconds=30)
        await coord.async_refresh()
        assert float(hass.states.get(RAM).state) == 0
        hass.states.async_set(SOC, "95")
        hass.states.async_set(SOC, "94")
        if not retry_before_control_tick:
            await coord.async_refresh()
            assert float(hass.states.get(RAM).state) == 0
        hass.states.async_set(SOC, "92")
        hass.states.async_set(SOC, "94")
        if retry_before_control_tick:
            await retry_plan_read(hass, coord, plan_read_error)
        else:
            await coord.async_refresh()
        assert float(hass.states.get(RAM).state) == 0
        now = boot + timedelta(seconds=60)
        await coord.async_refresh()
        if not retry_before_control_tick:
            await retry_plan_read(hass, coord, plan_read_error)
        assert float(hass.states.get(RAM).state) == 3000


@pytest.mark.parametrize(("control", "action", "watts", "resumes"), [
    ("off", "idle", 0, False),
    ("force_discharge", "discharge", -3000, False),
    ("charge_permission", "idle", 0, False),
    ("force_charge", "charge", 3000, True),
])
async def test_explicit_control_takes_priority_over_recovery(start_hass, control, action, watts, resumes):
    async with start_hass(
        0, 0, "5", pricing={"gx_minimum_soc_entity": GX},
        extra_states={GX: ("20", {"unit_of_measurement": "%"})},
    ) as (hass, coord):
        await select_mode(hass, "manual")
        for soc in (18, 19):
            hass.states.async_set(SOC, str(soc))
            await coord.async_refresh()
        assert hass.states.get(ACTION).attributes["soc_recovery_target"] == 21
        permission = {"entity_id": "switch.victron_charge_control_charge_allowed"}
        if control == "charge_permission":
            await hass.services.async_call("switch", "turn_off", permission, blocking=True)
        else:
            await select_mode(hass, control)
        await coord.async_refresh()
        status = hass.states.get(ACTION)
        assert status.state == action
        assert status.attributes.get("soc_recovery_target") is None
        assert float(hass.states.get(RAM).state) == watts

        if control == "charge_permission":
            await hass.services.async_call("switch", "turn_on", permission, blocking=True)
        else:
            await select_mode(hass, "manual")
        await coord.async_refresh()
        assert hass.states.get(ACTION).attributes.get("soc_recovery_target") == (21 if resumes else None)
        assert float(hass.states.get(RAM).state) == (3000 if resumes else 0)


@pytest.mark.parametrize(("offset", "start"), [(1, 19), (4, 16)])
async def test_offset_boundary_and_live_gx_target_change(start_hass, offset, start):
    async with start_hass(
        0, 0, "5", pricing={"gx_minimum_soc_entity": GX, "soc_recovery_offset": offset},
        extra_states={GX: ("20", {"unit_of_measurement": "%"})},
    ) as (hass, coord):
        await select_mode(hass, "auto")
        for soc, watts in ((start + 0.1, 0), (start, 3000), (19.5, 3000)):
            hass.states.async_set(SOC, str(soc))
            await coord.async_refresh()
            assert float(hass.states.get(RAM).state) == watts

        # A GX-only event must update the action without another SOC report or periodic refresh.
        for minimum, target, watts in ((31.12, 32.12, 3000), (18.5, None, 0)):
            hass.states.async_set(GX, str(minimum), {"unit_of_measurement": "%"})
            async with asyncio.timeout(4):
                while hass.states.get(ACTION).attributes.get("soc_recovery_target") != target:
                    await asyncio.sleep(0.05)
            await coord.config_entry.runtime_data.control.flush()
            assert float(hass.states.get(RAM).state) == watts


async def test_decimal_gx_minimum_starts_at_the_exact_default_offset(start_hass):
    async with start_hass(
        0, 0, "5", pricing={"gx_minimum_soc_entity": GX, "soc_recovery_target_offset": 4},
        extra_states={GX: ("33.3", {"unit_of_measurement": "%"})},
    ) as (hass, coord):
        await select_mode(hass, "manual")
        for soc, watts, target in (
            ("31.300000000000004", 0, None), ("31.3", 3000, 37.3),
            ("37.29", 3000, 37.3), ("37.3", 0, None),
        ):
            hass.states.async_set(SOC, soc)
            await coord.async_refresh()
            assert hass.states.get(ACTION).attributes["soc_recovery_target"] == target
            assert float(hass.states.get(RAM).state) == watts


@pytest.mark.parametrize("raise_max_soc", [False, True])
async def test_buffer_uses_available_room_below_live_max_soc(start_hass, raise_max_soc):
    async with start_hass(
        0, 0, "5", pricing={"gx_minimum_soc_entity": GX, "soc_recovery_target_offset": 3},
        extra_states={GX: ("94", {"unit_of_measurement": "%"}), SOC: ("92", {})},
    ) as (hass, coord):
        await select_mode(hass, "manual")
        await coord.async_refresh()
        assert hass.states.get(ACTION).attributes["soc_recovery_target"] == 95
        assert float(hass.states.get(RAM).state) == 3000
        if raise_max_soc:
            await number(coord, "max_soc").async_set_native_value(99)
        hass.states.async_set(SOC, "95")
        await coord.async_refresh()
        if raise_max_soc:
            assert hass.states.get(ACTION).attributes["soc_recovery_target"] == 97
            assert float(hass.states.get(RAM).state) == 3000
            await number(coord, "max_soc").async_set_native_value(95)
            await coord.async_refresh()
        status = hass.states.get(ACTION)
        assert status.state == "idle"
        assert status.attributes["soc_recovery_target"] is None
        assert status.attributes["soc_recovery_paused_by_max_soc"] is False
        assert float(hass.states.get(RAM).state) == 0


async def test_active_recovery_obeys_upper_soc_protection_and_hysteresis(start_hass):
    async with start_hass(
        0, 0, "5", pricing={"gx_minimum_soc_entity": GX},
        extra_states={GX: ("99", {"unit_of_measurement": "%"})},
    ) as (hass, coord):
        await select_mode(hass, "manual")
        # Default upper cutoff is 95% with two points of hysteresis.
        for soc, watts in ((91, 3000), (95, 0), (94, 0), (93, 0)):
            hass.states.async_set(SOC, str(soc))
            await coord.async_refresh()
            assert float(hass.states.get(RAM).state) == watts
            status = hass.states.get(ACTION)
            assert status.attributes["soc_recovery_target"] == (None if soc == 95 else 95)
            assert status.attributes["soc_recovery_paused_by_max_soc"] is (soc in (93, 94))
            assert status.state == ("charge" if watts else "idle")
        hass.states.async_set(SOC, "99")
        await coord.async_refresh()
        status = hass.states.get(ACTION)
        assert status.attributes.get("soc_recovery_target") is None
        assert status.attributes["soc_recovery_paused_by_max_soc"] is False


@pytest.mark.parametrize(("entity", "trigger_soc", "running_soc", "gx_minimum", "readings", "remaining_target"), [
    (SOC, "92", "94", "97", ("95", "94"), 95),
    (GX, "18", "19", "20", ("18", "20"), None),
])
async def test_recovery_keeps_each_reading_queued_during_a_permanent_setpoint_write(
    start_hass, entity, trigger_soc, running_soc, gx_minimum, readings, remaining_target,
):
    percent = {"unit_of_measurement": "%"}
    async with start_hass(
        0, 0, "5", pricing={CONF_GX_MINIMUM_SOC_ENTITY: GX}, extra_states={GX: (gx_minimum, percent)},
    ) as (hass, coord):
        await select_mode(hass, "manual")
        hass.states.async_set(SOC, trigger_soc)
        await coord.async_refresh()
        hass.states.async_set(SOC, running_soc)
        await coord.async_refresh()
        assert float(hass.states.get(RAM).state) == 3000

        client = coord.config_entry.runtime_data._client
        client.defer.add("permanent")
        hass.states.async_set(PERMANENT, "25")
        await coord.async_refresh()
        for reading in readings:
            hass.states.async_set(entity, reading, percent if entity == GX else {})
        client.defer.clear()
        hass.states.async_set(PERMANENT, "0")
        await hass.async_block_till_done()
        await coord.async_refresh()
        status = hass.states.get(ACTION)
        assert status.attributes["soc_recovery_target"] == remaining_target
        assert status.state == "idle"
        assert float(hass.states.get(RAM).state) == 0


async def test_live_recovery_confirms_release_observed_between_control_ticks(start_hass, monkeypatch):
    start = now = schedule_test_start(monkeypatch)
    monkeypatch.setattr(dt_util, "now", lambda time_zone=None: now)
    async with start_hass(
        0, 0, "5", pricing={CONF_GX_MINIMUM_SOC_ENTITY: GX},
        extra_states={GX: ("97", {"unit_of_measurement": "%"})},
    ) as (hass, coord):
        hass.states.async_set(SOC, "92")
        await select_mode(hass, "manual")
        await coord.async_refresh()
        assert float(hass.states.get(RAM).state) == 3000
        for soc in ("95", "94"):
            hass.states.async_set(SOC, soc)
            await coord.async_refresh()
            assert float(hass.states.get(RAM).state) == 0

        # Both samples arrive while the control tick is correcting the permanent setpoint.
        client = coord.config_entry.runtime_data._client
        client.writes.clear()
        client.defer.add("permanent")
        hass.states.async_set(PERMANENT, "25")
        await coord.async_refresh()
        for seconds, soc in ((1, "92.9"), (1.2, "93.1")):
            now = start + timedelta(seconds=seconds)
            hass.states.async_set(SOC, soc)
            await asyncio.sleep(0)
        client.defer.clear()
        hass.states.async_set(PERMANENT, "0")
        await coord.async_refresh()
        ram_writes = [(now, v) for role, v in client.writes if role == "ram"]
        assert hass.states.get(SOC).state == "93.1"
        for seconds, action, watts in ((2, "idle", 0), (30.9, "idle", 0), (31, "charge", 3000)):
            now = start + timedelta(seconds=seconds)
            await coord.async_refresh()
            status = hass.states.get(ACTION)
            assert status.attributes["soc_recovery_target"] == 95
            assert status.state == action
            assert float(hass.states.get(RAM).state) == watts
        assert all(watts == 0 for when, watts in ram_writes if when < start + timedelta(seconds=31))


@pytest.mark.parametrize("offset", [2, 4])
@pytest.mark.parametrize(("slot", "slot_watts"), [("idle", 0), ("discharge", -3000)])
async def test_sensor_driven_recovery_restart_confirms_after_max_soc(
    start_hass, offset, slot, slot_watts, monkeypatch,
):
    async with start_hass(
        0, 0, "5", pricing={"gx_minimum_soc_entity": GX, "soc_recovery_offset": offset},
        extra_states={GX: ("95", {"unit_of_measurement": "%"})},
    ) as (hass, coord):
        hass.states.async_set(SOC, "91")
        await select_mode(hass, "manual")
        start = schedule_test_start(monkeypatch)
        await hass.services.async_call("victron_charge_control", "set_hour_action", {
            "hour": start.hour, "action": slot,
        }, blocking=True)
        with patch.object(dt_util, "now", return_value=start) as now:
            # At offset four, hysteresis clears one sample before recovery starts.
            samples = [(0, 91, "charge", 3000), (1, 95, slot, slot_watts)]
            if offset == 4:
                samples.append((2, 92.9, slot, slot_watts))
            restart_soc = 92.9 if offset == 2 else 91
            samples.extend([
                (3, restart_soc, "idle", 0), (32, restart_soc, "idle", 0),
                (33, restart_soc, "charge", 3000),
            ])
            for seconds, soc, action, watts in samples:
                now.return_value = start + timedelta(seconds=seconds)
                hass.states.async_set(SOC, str(soc))
                await coord.async_refresh()
                assert hass.states.get(ACTION).state == action
                assert float(hass.states.get(RAM).state) == watts


async def test_recovery_idles_pv_export_while_awaiting_charge_restart(start_hass, monkeypatch):
    async with start_hass(
        0, 0, "5", pricing={
            "gx_minimum_soc_entity": GX, "soc_recovery_offset": 4,
            "solar_surplus_entity": "sensor.surplus",
        },
        extra_states={
            GX: ("95", {"unit_of_measurement": "%"}),
            "sensor.surplus": ("2000", {"device_class": "power", "unit_of_measurement": "W"}),
        },
    ) as (hass, coord):
        hass.states.async_set(SOC, "91")
        await select_mode(hass, "manual")
        await number(coord, "pv_charge_share").async_set_native_value(50)
        start = schedule_test_start(monkeypatch)
        with patch.object(dt_util, "now", return_value=start) as now:
            for seconds, soc, action, watts, target in (
                (0, 91, "charge", 3000, 95),
                (1, 95, "idle", 0, None),
                (2, 92.9, "idle", 0, None),
                (3, 92.9, "pv_charge", -1000, None),
                (4, 91, "idle", 0, 95),
                (33, 91, "idle", 0, 95),
                (34, 91, "charge", 3000, 95),
            ):
                now.return_value = start + timedelta(seconds=seconds)
                hass.states.async_set(SOC, str(soc))
                if seconds == 3:
                    await hass.services.async_call("victron_charge_control", "set_hour_action", {
                        "hour": start.hour, "action": "pv_charge",
                    }, blocking=True)
                await coord.async_refresh()
                assert float(hass.states.get(RAM).state) == watts
                status = hass.states.get(ACTION)
                assert status.state == action
                assert status.attributes["soc_recovery_target"] == target
                assert status.attributes["soc_recovery_paused_by_max_soc"] is False

            hass.states.async_set(GX, "90", {"unit_of_measurement": "%"})
            await coord.async_refresh()
            status = hass.states.get(ACTION)
            assert status.state == "pv_charge"
            assert status.attributes["soc_recovery_target"] is None
            assert float(hass.states.get(RAM).state) == -1000


@pytest.mark.parametrize("control", ["charge_permission", "charge_slot"])
async def test_new_charge_control_at_recovery_threshold_applies_on_first_update(start_hass, control):
    async with start_hass(
        0, 0, "5", pricing={"gx_minimum_soc_entity": GX},
        extra_states={GX: ("95", {"unit_of_measurement": "%"})},
    ) as (hass, coord):
        hass.states.async_set(SOC, "92")
        await select_mode(hass, "manual")
        hass.states.async_set(SOC, "95")
        await coord.async_refresh()
        permission = {"entity_id": "switch.victron_charge_control_charge_allowed"}
        if control == "charge_permission":
            await hass.services.async_call("switch", "turn_off", permission, blocking=True)
        assert float(hass.states.get(RAM).state) == 0

        hass.states.async_set(SOC, "92.9")
        if control == "charge_permission":
            await hass.services.async_call("switch", "turn_on", permission, blocking=True)
        else:
            await hass.services.async_call("victron_charge_control", "set_hour_action", {
                "hour": dt_util.now().hour, "action": "charge",
            }, blocking=True)
        await coord.async_refresh()
        assert hass.states.get(ACTION).state == "charge"
        assert float(hass.states.get(RAM).state) == 3000


async def test_invalid_gx_reading_leaves_ordinary_control_available(start_hass):
    async with start_hass(
        0, 0, "5", pricing={"gx_minimum_soc_entity": GX},
        extra_states={GX: ("20", {"unit_of_measurement": "%"})},
    ) as (hass, coord):
        hass.states.async_set(SOC, "18")
        await select_mode(hass, "manual")
        await coord.async_refresh()
        hass.states.async_set(SOC, "19")
        for value, unit in (("100", "W"), ("101", "%"), ("NaN", "%"), ("unavailable", "%")):
            hass.states.async_set(GX, value, {"unit_of_measurement": unit})
            await coord.async_refresh()
            assert hass.states.get(ACTION).state == "idle"
            assert hass.states.get(ACTION).attributes["soc_recovery_pause_reason"] == "gx_minimum_unavailable"
            assert float(hass.states.get(RAM).state) == 0
        await hass.services.async_call("victron_charge_control", "set_hour_action", {
            "hour": dt_util.now().hour, "action": "charge",
        }, blocking=True)
        await coord.async_refresh()
        assert hass.states.get(ACTION).state == "charge"
        assert hass.states.get(ACTION).attributes.get("soc_recovery_target") is None
        assert hass.states.get(ACTION).attributes["soc_recovery_pause_reason"] == "gx_minimum_unavailable"
        assert float(hass.states.get(RAM).state) == 3000
        await hass.services.async_call("victron_charge_control", "set_hour_action", {
            "hour": dt_util.now().hour, "action": "idle",
        }, blocking=True)
        hass.states.async_set(GX, "20", {"unit_of_measurement": "%"})
        await coord.async_refresh()
        status = hass.states.get(ACTION)
        assert status.state == "charge"
        assert status.attributes["soc_recovery_target"] == 21
        assert status.attributes["soc_recovery_pause_reason"] is None
        assert float(hass.states.get(RAM).state) == 3000


@pytest.mark.parametrize(("slot", "slot_watts"), [("pv_charge", -1000), ("discharge", -5000)])
async def test_unavailable_gx_blocks_export_until_live_target_is_reached(start_hass, slot, slot_watts):
    async with start_hass(
        0, 0, "5", pricing={"gx_minimum_soc_entity": GX, "solar_surplus_entity": "sensor.surplus"},
        extra_states={
            GX: ("20", {"unit_of_measurement": "%"}),
            "sensor.surplus": ("2000", {"device_class": "power", "unit_of_measurement": "W"}),
        },
    ) as (hass, coord):
        hass.states.async_set(SOC, "18")
        await select_mode(hass, "manual")
        await number(coord, "pv_charge_share").async_set_native_value(50)
        await hass.services.async_call("victron_charge_control", "set_hour_action", {
            "hour": dt_util.now().hour, "action": slot,
        }, blocking=True)
        await coord.async_refresh()
        assert float(hass.states.get(RAM).state) == 3000
        hass.states.async_remove(GX)
        hass.states.async_set(SOC, "19")
        await coord.async_refresh()
        assert hass.states.get(ACTION).state == "idle"
        assert hass.states.get(ACTION).attributes["soc_recovery_pause_reason"] == "gx_minimum_unavailable"
        assert float(hass.states.get(RAM).state) == 0

        # A lower live target completes recovery and immediately releases the slot.
        hass.states.async_set(GX, "18", {"unit_of_measurement": "%"})
        await coord.async_refresh()
        status = hass.states.get(ACTION)
        assert status.state == slot
        assert status.attributes["soc_recovery_pause_reason"] is None
        assert status.attributes["soc_recovery_target"] is None
        assert float(hass.states.get(RAM).state) == slot_watts


async def test_gx_target_reached_during_a_ram_write_corrects_the_command(start_hass):
    async with start_hass(
        0, 0, "5", pricing={"gx_minimum_soc_entity": GX},
        extra_states={GX: ("20", {"unit_of_measurement": "%"})},
    ) as (hass, coord):
        await select_mode(hass, "manual")
        client = coord.config_entry.runtime_data._client
        client.writes.clear()
        client.defer.add("ram")
        hass.states.async_set(SOC, "18")
        await coord.async_refresh()
        client.defer.clear()
        hass.states.async_set(GX, "17", {"unit_of_measurement": "%"})
        await coord.async_refresh()
        ram_writes = [v for role, v in client.writes if role == "ram"]
        assert ram_writes == [3000, 0]
        assert hass.states.get(ACTION).state == "idle"
        assert hass.states.get(ACTION).attributes.get("soc_recovery_target") is None


@pytest.mark.parametrize("mode", ["auto", "manual"])
@pytest.mark.parametrize("idle", [0, 20])
async def test_meter_pauses_recovery_without_losing_live_target_or_charge_permission(start_hass, mode, idle):
    grid = "sensor.site_grid"
    meter = "switch.victron_charge_control_measured_grid_import_limit"
    async with start_hass(
        0, 0, "5", pricing={"gx_minimum_soc_entity": GX, "grid_power_entity": grid},
        extra_states={
            GX: ("20", {"unit_of_measurement": "%"}),
            grid: ("6000", {"unit_of_measurement": "W", "device_class": "power"}),
            RAM: (str(idle), {}), PERMANENT: (str(idle), {}),
        },
    ) as (hass, coord):
        await number(coord, "idle_setpoint").async_set_native_value(idle)
        await number(coord, "max_grid_setpoint").async_set_native_value(5000)
        await hass.services.async_call("switch", "turn_on", {"entity_id": meter}, blocking=True)
        await select_mode(hass, mode)
        hass.states.async_set(SOC, "18")
        for reading, reason in (
            ("6000", "import_limit_reached"),
            ("unavailable", "grid_meter_unavailable"),
        ):
            hass.states.async_set(grid, reading, {"unit_of_measurement": "W", "device_class": "power"})
            await coord.async_refresh()
            status = hass.states.get(ACTION)
            assert status.state == "idle"
            assert status.attributes["soc_recovery_target"] == 21
            assert status.attributes["soc_recovery_pause_reason"] == reason
            assert status.attributes["soc_recovery_paused_by_max_soc"] is False
            assert hass.states.get(meter).attributes["limit_status"] == reason
            assert float(hass.states.get(RAM).state) == idle
            hass.states.async_set(SOC, "18.5" if reading == "6000" else "18.6")
            assert hass.states.get(ACTION).attributes["soc_recovery_pause_reason"] == reason

        hass.states.async_set(SOC, "19")
        # Net export beyond the fallback's settling range establishes new headroom.
        hass.states.async_set(grid, "-6000", {"unit_of_measurement": "W", "device_class": "power"})
        await coord.async_refresh()
        assert hass.states.get(ACTION).state == "charge"
        assert hass.states.get(ACTION).attributes["soc_recovery_target"] == 21
        assert hass.states.get(ACTION).attributes["soc_recovery_pause_reason"] is None
        assert 0 < float(hass.states.get(RAM).state) <= 5000

        hass.states.async_set(grid, "unavailable", {"unit_of_measurement": "W", "device_class": "power"})
        await coord.async_refresh()
        assert hass.states.get(ACTION).state == "idle"

        await hass.services.async_call("switch", "turn_off", {
            "entity_id": "switch.victron_charge_control_charge_allowed",
        }, blocking=True)
        hass.states.async_set(grid, "0", {"unit_of_measurement": "W", "device_class": "power"})
        await coord.async_refresh()
        assert hass.states.get(ACTION).attributes["soc_recovery_target"] is None
        assert hass.states.get(meter).attributes["limit_status"] == "inactive"
        assert float(hass.states.get(RAM).state) == idle


async def test_grid_only_recovery_retains_priority_until_independent_charge_reaches_target(start_hass, monkeypatch):
    grid = "sensor.site_grid"
    meter = "switch.victron_charge_control_measured_grid_import_limit"
    surplus = "sensor.surplus"
    power = {"unit_of_measurement": "W", "device_class": "power"}
    now = schedule_test_start(monkeypatch)
    monkeypatch.setattr(dt_util, "now", lambda zone=None: now.astimezone(zone or dt_util.DEFAULT_TIME_ZONE))
    monkeypatch.setattr(dt_util, "utcnow", lambda: now.astimezone(UTC))
    async with start_hass(
        0, 0, "5", pricing={
            "gx_minimum_soc_entity": GX, "grid_power_entity": grid, "solar_surplus_entity": surplus,
        },
        extra_states={GX: ("20", {"unit_of_measurement": "%"}), grid: ("4000", power), surplus: ("2000", power)},
    ) as (hass, coord):
        await select_mode(hass, "manual")
        await number(coord, "max_grid_setpoint").async_set_native_value(5000)
        await number(coord, "pv_charge_share").async_set_native_value(50)
        await hass.services.async_call("switch", "turn_on", {"entity_id": meter}, blocking=True)
        hass.states.async_set(SOC, "18")
        await hass.services.async_call("victron_charge_control", "set_hour_action", {
            "hour": now.hour, "action": "pv_charge",
        }, blocking=True)

        for soc, grid_w, ram_w, charge_w, reason in (
            (18, 4000, 5000, 1000, None),
            (19, 5000, 5000, 1000, None),  # The first 1 kW charge reaches the meter.
            (19, 6500, 0, 0, "import_limit_reached"),  # Household demand increases by 1.5 kW.
            (19, 5500, 0, 0, "import_limit_reached"),
            (19, 3500, 0, 0, "import_limit_reached"),  # A single falling report can still be inverter response.
            (19, 3500, 5000, 1500, None),  # Headroom has returned at 19%, even though the site imports.
            (19, 5000, 5000, 1500, None),
            (19, "unavailable", 0, 0, "grid_meter_unavailable"),
            (19, 3500, 5000, 1500, None),  # Fresh metering resumes recovery at 19%.
            (19, 5000, 5000, 1500, None),
            (19, 9000, 0, 0, "import_limit_reached"),
            (14, 6500, 0, 0, "import_limit_reached"),  # Even with native ESS recharge in the meter reading.
        ):
            now += timedelta(seconds=5)
            hass.states.async_set(SOC, str(soc))
            hass.states.async_set(grid, str(grid_w), power)
            await coord.async_refresh()

            status = hass.states.get(ACTION)
            assert status.state == ("idle" if reason else "charge")
            assert status.attributes["soc_recovery_target"] == 21
            assert status.attributes["soc_recovery_pause_reason"] == reason
            assert hass.states.get(meter).attributes["estimated_charge_w"] == charge_w
            assert float(hass.states.get(RAM).state) == ram_w

        # An independent charge supplies the last SOC increase and releases the PV slot.
        hass.states.async_set(SOC, "21")
        await coord.async_refresh()
        status = hass.states.get(ACTION)
        assert status.state == "pv_charge"
        assert status.attributes["soc_recovery_target"] is None
        assert status.attributes["soc_recovery_pause_reason"] is None
        assert float(hass.states.get(RAM).state) == -1000


@pytest.mark.parametrize("battery_first", [False, True], ids=["grid-first", "battery-first"])
@pytest.mark.parametrize("separation,expected,status", [(12, 4500, "active"), (12.001, 5000, "fallback")])
async def test_recovery_uses_a_settled_pair_within_twelve_seconds(
    start_hass, monkeypatch, battery_first, separation, expected, status,
):
    grid, battery = "sensor.site_grid", "sensor.battery_power"
    feedback = "switch.victron_charge_control_battery_power_control"
    power = {"unit_of_measurement": "W", "device_class": "power"}
    now = dt_util.utcnow()
    monkeypatch.setattr(dt_util, "utcnow", lambda: now)
    from .policy_gx import PolicyGX
    from custom_components.victron_charge_control.victron.control import Control

    # The GX and HA meter use different time bases on a shared deterministic clock.
    origin = now
    from itertools import count
    sequence = count()

    def clock():
        return (now - origin).total_seconds() + next(sequence) * 1e-12
    monkeypatch.setattr(PolicyGX, "clock", lambda self: clock() + self.now)
    monkeypatch.setattr("custom_components.victron_charge_control.victron.runtime.Control",
                        lambda *args, **kw: Control(*args, clock=clock, **kw))
    monkeypatch.setattr("homeassistant.core.time", Mock(wraps=time, time=lambda: now.timestamp()))
    async with start_hass(
        0, 0, "5", pricing={"gx_minimum_soc_entity": GX, "grid_power_entity": grid, "battery_power_entity": battery},
        extra_states={GX: ("20", {"unit_of_measurement": "%"}), grid: ("2000", power), battery: ("0", power)},
    ) as (hass, coord):
        await number(coord, "max_grid_setpoint").async_set_native_value(5000)
        assert hass.states.is_state(feedback, "off")
        assert hass.states.get(feedback).attributes["source_available"]
        for switch in ("switch.victron_charge_control_measured_grid_import_limit", feedback):
            await hass.services.async_call("switch", "turn_on", {"entity_id": switch}, blocking=True)
        await select_mode(hass, "manual")
        hass.states.async_set(SOC, "18")
        await coord.async_refresh()
        assert hass.states.get(ACTION).attributes["soc_recovery_target"] == 21
        assert float(hass.states.get(RAM).state) == 5000

        readings = [(grid, "5000"), (battery, "3500")]
        if battery_first:
            readings.reverse()
        for delay, (entity, value) in zip((5, separation), readings, strict=True):
            now += timedelta(seconds=delay)
            client = coord.config_entry.runtime_data._client
            for role, name in (("ram", RAM), ("permanent", PERMANENT), ("soc", SOC), ("feed_in", "number.max_grid_feed_in")):
                client._record(role, hass.states.get(name))
            hass.states.async_set(entity, value, power)
            await coord.async_refresh()
        assert hass.states.get(feedback).attributes["feedback_status"] == status
        assert float(hass.states.get(RAM).state) == expected


@pytest.mark.parametrize("plan_unavailable", [False, True])
async def test_off_retains_lower_soc_crossing_until_above_hysteresis(
    restart_hass, plan_read_error, plan_unavailable, monkeypatch,
):
    from .policy_gx import PolicyGX

    monkeypatch.setattr(PolicyGX, "startup_peak", 50)
    if plan_unavailable:
        plan_read_error.set()
    async with restart_hass(0, 0, "5", extra_states={SOC: ("50", {})}) as (hass, coord):
        for value in ("10", "11"):
            hass.states.async_set(SOC, value)
            await coord.async_refresh()
        if plan_unavailable:
            await retry_plan_read(hass, coord, plan_read_error)
        await select_mode(hass, "force_discharge")
        assert float(hass.states.get(RAM).state) == 0
        hass.states.async_set(SOC, "12")
        await coord.async_refresh()
        assert float(hass.states.get(RAM).state) == 0
        await select_mode(hass, "off")
        hass.states.async_set(SOC, "12.1")
        await select_mode(hass, "force_discharge")
        assert float(hass.states.get(RAM).state) == -3000
