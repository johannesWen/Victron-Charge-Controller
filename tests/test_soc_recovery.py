"""GX minimum SOC recovery through Home Assistant and simulated Victron numbers."""

import asyncio

import pytest

from homeassistant.util import dt as dt_util

from .test_next_tick import number
from .test_ram_setpoint import RAM
from .test_tariffs import select_mode, start_hass  # noqa: F401

GX = "number.gx_minimum_soc"
SOC = "sensor.battery_soc"
ACTION = "sensor.victron_charge_control_desired_action"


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
            assert hass.states.get(ACTION).attributes.get("soc_recovery_target") == (99 if watts else None)


async def test_invalid_gx_reading_leaves_ordinary_control_available(start_hass):
    async with start_hass(
        0, 0, "5", pricing={"gx_minimum_soc_entity": GX},
        extra_states={GX: ("20", {"unit_of_measurement": "%"})},
    ) as (hass, coord):
        hass.states.async_set(SOC, "18")
        await select_mode(hass, "manual")
        for value, unit in (("100", "W"), ("101", "%"), ("NaN", "%"), ("unavailable", "%")):
            hass.states.async_set(GX, value, {"unit_of_measurement": unit})
            await coord.async_refresh()
            assert hass.states.get(ACTION).state == "idle"
            assert float(hass.states.get(RAM).state) == 0
        await hass.services.async_call("victron_charge_control", "set_hour_action", {
            "hour": dt_util.now().hour, "action": "charge",
        }, blocking=True)
        await coord.async_refresh()
        assert hass.states.get(ACTION).state == "charge"
        assert hass.states.get(ACTION).attributes.get("soc_recovery_target") is None
        assert float(hass.states.get(RAM).state) == 3000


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
