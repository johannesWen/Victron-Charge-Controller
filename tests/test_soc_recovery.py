"""GX minimum SOC recovery through Home Assistant and simulated Victron numbers."""

import asyncio
from datetime import timedelta
from unittest.mock import patch

import pytest

from homeassistant.helpers.storage import Store
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from .test_next_tick import number
from .test_ram_setpoint import RAM
from .test_tariffs import select_mode, start_hass  # noqa: F401

GX = "number.gx_minimum_soc"
SOC = "sensor.battery_soc"
ACTION = "sensor.victron_charge_control_desired_action"


@pytest.fixture
def restart_hass(start_hass, monkeypatch):
    """Keep the per-entry plan on disk across isolated HA instances."""
    monkeypatch.setattr("custom_components.victron_charge_control.coordinator.Store", Store)
    return start_hass


async def test_recovery_reaches_the_live_minimum_before_returning_to_idle(start_hass):
    async with start_hass(
        0, 0, "5", pricing={"gx_minimum_soc_entity": GX},
        extra_states={GX: ("20", {"unit_of_measurement": "%"})},
    ) as (hass, coord):
        await number(coord, "min_soc").async_set_native_value(30)
        await select_mode(hass, "manual")

        for soc, action, watts, target in (
            (19, "idle", 0, None),
            (18, "charge", 3000, 20),
            (19, "charge", 3000, 20),
            (20, "idle", 0, None),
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
            (17, "charge", 3000, 20),
            (20, slot, slot_watts, None),
            (18, "charge", 3000, 20),
        ):
            hass.states.async_set(SOC, str(soc))
            await coord.async_refresh()
            status = hass.states.get(ACTION)
            assert status.state == action
            assert status.attributes.get("soc_recovery_target") == target
            assert float(hass.states.get(RAM).state) == watts


@pytest.mark.parametrize("underway", [True, False])
async def test_restart_at_intermediate_soc_resumes_only_unfinished_recovery(restart_hass, underway):
    states = {GX: ("20", {"unit_of_measurement": "%"}), SOC: ("19", {})}
    async with restart_hass(
        0, 0, "5", pricing={"gx_minimum_soc_entity": GX}, extra_states=states,
    ) as (hass, coord):
        await select_mode(hass, "manual")
        if underway:
            hass.states.async_set(SOC, "18")
            await coord.async_refresh()
            hass.states.async_set(SOC, "19")
        await coord.async_refresh()
        assert float(hass.states.get(RAM).state) == (3000 if underway else 0)

    async with restart_hass(0, 0, "5", extra_states=states) as (hass, _):
        status = hass.states.get(ACTION)
        assert status.state == ("charge" if underway else "idle")
        assert status.attributes["soc_recovery_target"] == (20 if underway else None)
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
        assert hass.states.get(ACTION).attributes["soc_recovery_target"] == 20
        assert float(hass.states.get(RAM).state) == 3000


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
        assert float(hass.states.get(RAM).state) == 0
        hass.states.async_set(missing, *states[missing])
        await coord.async_refresh()
        status = hass.states.get(ACTION)
        assert status.state == "charge"
        assert status.attributes["soc_recovery_target"] == 20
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
        await select_mode(hass, "manual")
        await coord.async_refresh()
        assert hass.states.get(ACTION).attributes["soc_recovery_target"] == 20
        assert float(hass.states.get(RAM).state) == 3000


async def test_restored_recovery_preserves_upper_soc_hysteresis(restart_hass):
    states = {GX: ("97", {"unit_of_measurement": "%"}), SOC: ("94", {})}
    async with restart_hass(
        0, 0, "5", pricing={"gx_minimum_soc_entity": GX}, extra_states=states,
    ) as (hass, coord):
        await select_mode(hass, "manual")
        for soc in ("92", "95", "94"):
            hass.states.async_set(SOC, soc)
            await coord.async_refresh()
        assert hass.states.get(ACTION).attributes["soc_recovery_paused_by_max_soc"] is True
        assert float(hass.states.get(RAM).state) == 0

    async with restart_hass(0, 0, "5", extra_states=states) as (hass, _):
        status = hass.states.get(ACTION)
        assert status.state == "idle"
        assert status.attributes["soc_recovery_target"] == 97
        assert status.attributes["soc_recovery_paused_by_max_soc"] is True
        assert float(hass.states.get(RAM).state) == 0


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
        assert hass.states.get(ACTION).attributes["soc_recovery_target"] == 20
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
        assert hass.states.get(ACTION).attributes.get("soc_recovery_target") == (20 if resumes else None)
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
        for minimum, target, watts in ((23, 23, 3000), (19, None, 0)):
            hass.states.async_set(GX, str(minimum), {"unit_of_measurement": "%"})
            async with asyncio.timeout(4):
                while hass.states.get(ACTION).attributes.get("soc_recovery_target") != target:
                    await asyncio.sleep(0.05)
            assert float(hass.states.get(RAM).state) == watts


async def test_decimal_gx_minimum_starts_at_the_exact_default_offset(start_hass):
    async with start_hass(
        0, 0, "5", pricing={"gx_minimum_soc_entity": GX},
        extra_states={GX: ("33.3", {"unit_of_measurement": "%"})},
    ) as (hass, coord):
        await select_mode(hass, "manual")
        for soc, watts in (("31.300000000000004", 0), ("31.3", 3000)):
            hass.states.async_set(SOC, soc)
            await coord.async_refresh()
            assert float(hass.states.get(RAM).state) == watts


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
            assert status.attributes["soc_recovery_target"] == 99
            assert status.attributes["soc_recovery_paused_by_max_soc"] is (watts == 0)
            assert status.state == ("charge" if watts else "idle")
        hass.states.async_set(SOC, "99")
        await coord.async_refresh()
        status = hass.states.get(ACTION)
        assert status.attributes.get("soc_recovery_target") is None
        assert status.attributes["soc_recovery_paused_by_max_soc"] is False


@pytest.mark.parametrize("offset", [2, 4])
@pytest.mark.parametrize(("slot", "slot_watts"), [("idle", 0), ("discharge", -3000)])
async def test_sensor_driven_recovery_restart_confirms_after_max_soc(
    start_hass, offset, slot, slot_watts,
):
    async with start_hass(
        0, 0, "5", pricing={"gx_minimum_soc_entity": GX, "soc_recovery_offset": offset},
        extra_states={GX: ("95", {"unit_of_measurement": "%"})},
    ) as (hass, coord):
        hass.states.async_set(SOC, "91")
        await select_mode(hass, "manual")
        start = dt_util.now().replace(minute=0, second=0, microsecond=0)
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


async def test_recovery_idles_pv_export_while_awaiting_charge_restart(start_hass):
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
        start = dt_util.now().replace(minute=0, second=0, microsecond=0)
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

            hass.states.async_set(GX, "91", {"unit_of_measurement": "%"})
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
        assert status.attributes["soc_recovery_target"] == 20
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
        hass.states.async_set(GX, "19", {"unit_of_measurement": "%"})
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
        ram_writes = []

        async def change_minimum_during_write(call):
            entity_id, value = call.data["entity_id"], call.data["value"]
            if entity_id == RAM:
                ram_writes.append(value)
                if value == 3000:
                    hass.states.async_set(GX, "18", {"unit_of_measurement": "%"})
            hass.states.async_set(entity_id, str(value))

        hass.services.async_register("number", "set_value", change_minimum_during_write)
        hass.states.async_set(SOC, "18")
        await coord.async_refresh()
        assert ram_writes == [3000, 0]
        assert hass.states.get(ACTION).state == "idle"
        assert hass.states.get(ACTION).attributes.get("soc_recovery_target") is None


@pytest.mark.parametrize("mode", ["auto", "manual"])
async def test_meter_pauses_recovery_without_losing_live_target_or_charge_permission(start_hass, mode):
    grid = "sensor.site_grid"
    meter = "switch.victron_charge_control_measured_grid_import_limit"
    async with start_hass(
        0, 0, "5", pricing={"gx_minimum_soc_entity": GX, "grid_power_entity": grid},
        extra_states={
            GX: ("20", {"unit_of_measurement": "%"}),
            grid: ("6000", {"unit_of_measurement": "W", "device_class": "power"}),
        },
    ) as (hass, coord):
        await number(coord, "max_grid_setpoint").async_set_native_value(5000)
        await hass.services.async_call("switch", "turn_on", {"entity_id": meter}, blocking=True)
        await select_mode(hass, mode)
        hass.states.async_set(SOC, "18")
        for reading, watts, reason in (
            ("6000", 5000, "import_limit_reached"),
            ("unavailable", 0, "grid_meter_unavailable"),
        ):
            hass.states.async_set(grid, reading, {"unit_of_measurement": "W", "device_class": "power"})
            await coord.async_refresh()
            status = hass.states.get(ACTION)
            assert status.state == "idle"
            assert status.attributes["soc_recovery_target"] == 20
            assert status.attributes["soc_recovery_paused_by_max_soc"] is False
            assert hass.states.get(meter).attributes["limit_status"] == reason
            assert float(hass.states.get(RAM).state) == watts

        hass.states.async_set(SOC, "19")
        # Net export beyond the fallback's settling range establishes new headroom.
        hass.states.async_set(grid, "-6000", {"unit_of_measurement": "W", "device_class": "power"})
        await coord.async_refresh()
        assert hass.states.get(ACTION).state == "charge"
        assert hass.states.get(ACTION).attributes["soc_recovery_target"] == 20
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
        assert float(hass.states.get(RAM).state) == 0
