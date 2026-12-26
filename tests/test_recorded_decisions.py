"""Recorded historical control evidence through the authenticated card API."""

import asyncio
import json
from pathlib import Path

import pytest
from homeassistant.core import Context
from homeassistant.util import dt as dt_util

from dev.gx.tests.test_protocol import RAM, eventually

from .test_gx_actions import OPTIMIZED, set_mode
from .test_gx_flow import controller_hass as controller_hass, gx as gx, gx_entry
from .test_gx_replay import ACTION, switch, wait_for_write, writes as writes
from .test_measurements import saved_rows, setup
from .test_recording import action, recording_rows, websocket
from .test_recording_export import download
from .test_recent_history import marker_api as marker_api
from .test_tariffs import SELL, publish_intervals, set_tariff

pytestmark = pytest.mark.parametrize("gx", [{"reports": {
    **OPTIMIZED, "settings/0/Settings/CGwacs/BatteryLife/MinimumSocLimit": 96,
}}], indirect=True)


async def test_same_soc_retains_the_actual_latch_history(controller_hass, gx, writes, marker_api):
    hass = controller_hass
    hass.states.async_set("sensor.surplus", "1500", {"unit_of_measurement": "W"})
    await setup(hass, gx, solar_surplus_entity="sensor.surplus")
    await hass.services.async_call("number", "set_value", {
        "entity_id": "number.victron_charge_control_min_soc", "value": 20,
    }, blocking=True)
    await action(hass, "start_recording", profile="long_term")
    await set_mode(hass, "force_discharge")
    await eventually(lambda: (RAM, -4500) in writes)
    for value in (20.1, 20, 20.1):
        await gx.control(soc=value)
        await eventually(lambda: hass.states.is_state("sensor.victron_charge_control_battery_soc", str(value)))
        assert hass.states.is_state(ACTION, "discharge")
    await eventually(lambda: (RAM, -1500) in writes)
    await gx.control(soc=18)
    await eventually(lambda: hass.states.is_state(ACTION, "idle"))
    await eventually(lambda: (RAM, 0) in writes)
    saved = await action(hass, "stop_recording")
    rows = await recording_rows(hass, saved["session_id"])
    decisions = [row["data"] for row in rows if row["kind"] == "decision"]
    archive = await download(marker_api, saved)
    exported = [json.loads(line)["data"] for line in archive["decisions.jsonl"].splitlines()]
    assert [(d["soc"], d["latches"], d["target_setpoint_w"]) for d in exported] == [
        (d["soc"], d["latches"], d["target_setpoint_w"]) for d in decisions
    ]
    approaches = [d for d in decisions if d["soc"] == 20.1]
    assert approaches
    assert any("min_soc" in d["reasons"] and d["desired_action"] == "idle" for d in decisions)
    assert len({d["decision_id"] for d in decisions}) == len(decisions)
    assert next(d for d in decisions if d["soc"] == 20)["latches"]["discharge_solar_only"]
    for decision, solar_only, base, target in (
        (approaches[0], False, -3000, -4500), (approaches[-1], True, 0, -1500)
    ):
        assert decision["previous_latches"]["discharge_solar_only"] is solar_only
        assert decision["latches"]["discharge_solar_only"] is solar_only
        assert decision["demand"]["discharge"]
        assert decision["provisional_action"] == decision["desired_action"] == decision["dispatch"] == "discharge"
        assert decision["calculation"]["setting_w"] == base
        assert decision["calculation"]["surplus_w"] == -1500
        assert decision["target_setpoint_w"] == target
        assert ("solar_only" in decision["reasons"]) is solar_only


async def test_settings_are_historical_and_identifiers_never_leave_ha(controller_hass, gx):
    hass = controller_hass
    owner = await hass.auth.async_create_user("private_owner")
    entry = await setup(hass, gx)
    await action(hass, "start_recording")
    context = Context(user_id=owner.id)
    service = "victron_charge_control"
    await hass.services.async_call(service, "set_fixed_plan_name", {
        "plan": 1, "name": "private_plan",
    }, blocking=True, context=context)
    hour = dt_util.now().hour
    await hass.services.async_call(service, "set_fixed_plan_hour", {
        "plan": 1, "hour": hour, "action": "charge",
    }, blocking=True, context=context)
    await hass.services.async_call("select", "select_option", {
        "entity_id": "select.victron_charge_control_active_fixed_plan", "option": "1",
    }, blocking=True, context=context)
    await set_mode(hass, "manual")
    await eventually(lambda: hass.states.is_state(ACTION, "charge"))
    automation = Context(parent_id="private_parent")
    hass.bus.async_listen_once("automation_triggered", lambda _: None)
    hass.bus.async_fire("automation_triggered", context=automation)
    await hass.services.async_call("number", "set_value", {
        "entity_id": "number.victron_charge_control_charge_power", "value": 2000,
    }, blocking=True, context=automation)
    rows = await saved_rows(hass)
    revisions = {r["data"]["revision"]: r["data"] for r in rows if r["kind"] == "settings"}
    assert revisions
    assert next(iter(revisions.values()))["values"]["control_mode"] == "off"
    assert any(r["origin"] == "user" and r["values"]["fixed_plans"]["1"]["charge_hours"] == [hour]
               for r in revisions.values())
    decisions = [r["data"] for r in rows if r["kind"] == "decision" and r["data"]["dispatch"] == "charge"]
    before, after = (revisions[d["revision"]] for d in (decisions[0], decisions[-1]))
    assert before["values"]["active_fixed_plan"] == 1
    assert before["values"]["charge_power"] == 3000
    assert before["values"]["charge_hours"] and "fixed_plans" not in decisions[0]
    assert after["changes"]["charge_power"] == {"old": 3000, "new": 2000}
    assert after["origin"] == "automation"
    for private in (context.id, automation.id, owner.id, "private_", entry.entry_id):
        assert private not in str(rows)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await action(hass, "start_recording")
    restored = next(r["data"] for r in await saved_rows(hass) if r["kind"] == "settings")
    assert restored["values"]["active_fixed_plan"] == 1
    assert restored["values"]["charge_hours"] == before["values"]["charge_hours"]


async def test_prices_and_actual_limiting_steps_while_feed_in_changes(controller_hass, gx, monkeypatch):
    hass = controller_hass
    monkeypatch.setenv("VICTRON_DEV_FORECAST", "1")
    monkeypatch.delenv("SOLCAST_API_KEY", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "dev"))
    await setup(hass, gx, import_price_formula="price + 2")
    await eventually(lambda: hass.states.is_state("sensor.victron_charge_control_solar_forecast_status", "ready"))
    await action(hass, "start_recording")
    publish_intervals(hass, "sensor.private_price")
    await set_tariff(hass, SELL, "price - 10 # private_comment")
    await switch(hass, "grid_feed_in_control", True)
    await set_mode(hass, "force_discharge")
    hass.states.async_set("sensor.private_price", "unavailable")
    await gx.control(soc=61)
    await eventually(lambda: hass.states.is_state("sensor.victron_charge_control_battery_soc", "61"))
    rows = await saved_rows(hass)
    revisions = {r["data"]["revision"]: r["data"]["values"] for r in rows if r["kind"] == "settings"}
    decisions = [r["data"] for r in rows if r["kind"] == "decision" and r["data"]["dispatch"] == "discharge"]
    reduced = decisions[0]
    assert reduced["sell_ct_per_kwh"] == -5
    assert reduced["unconstrained_w"] == -3000 and reduced["target_setpoint_w"] == 0
    assert reduced["calculation"]["limits_w"] == 3000
    assert "reduced_feed_in" in reduced["reasons"]
    values = revisions[reduced["revision"]]
    assert values["buy_eur_per_kwh"] == .07 and values["sell_eur_per_kwh"] == -.05
    assert values["buy_reference_max_ct_per_kwh"] == 17 and values["sell_reference_min_ct_per_kwh"] == -5
    assert [period["sell_ct_per_kwh"] for period in values["prices"]] == [-5, 5]
    assert values["forecast_status"] == "ready" and values["forecast"][0]["power_kw"] >= 0
    outage = next(d for d in decisions if "sell_price_unavailable" in d["reasons"])
    unavailable = revisions[outage["revision"]]
    assert unavailable["sell_eur_per_kwh"] is None and unavailable["buy_eur_per_kwh"] is None
    assert not unavailable["prices"] and unavailable["sell_reference_min_ct_per_kwh"] is None
    assert decisions[-1]["sell_ct_per_kwh"] is None
    assert "sell_price_unavailable" in decisions[-1]["reasons"]
    assert decisions[-1]["target_setpoint_w"] == -3000
    assert "private_" not in str(rows)


async def test_measured_charge_explains_feedback_and_missing_phase(controller_hass, gx, writes):
    hass = controller_hass
    pair = {"battery": 2500, "grid": 3300}
    await gx.control(**pair)
    hass.states.async_set("sensor.load", "500", {"unit_of_measurement": "W"})
    await setup(hass, gx, grid_consumer_entity="sensor.load")
    await switch(hass, "grid_consumer", True)
    await action(hass, "start_recording", profile="long_term")
    await switch(hass, "battery_power_control", True)
    await switch(hass, "measured_grid_import_limit", True)
    await set_mode(hass, "force_charge")
    await wait_for_write(writes, RAM, 3000)
    await asyncio.sleep(5.1)
    await gx.control(**pair)
    await wait_for_write(writes, RAM, 3800)
    await gx.control(grid=4200)
    feedback = "switch.victron_charge_control_battery_power_control"
    await eventually(lambda: hass.states.get(feedback).attributes["feedback_status"] == "waiting")
    writes.clear()
    await gx.control(phase_loss=True)
    await wait_for_write(writes, RAM, 0)
    await eventually(lambda: hass.states.is_state(ACTION, "idle"))
    decisions = [r["data"] for r in await saved_rows(hass) if r["kind"] == "decision"]
    paired = next(d for d in decisions if d["target_setpoint_w"] == 3800)
    assert paired["feedback_source"] == "grid_and_battery"
    assert paired["feedback_status"] == "active" and paired["battery_age_seconds"] >= 0
    assert paired["feedback_grid_w"] == 3300
    unpaired = next(d for d in decisions if d["meter_w"] == 4200)
    assert unpaired["feedback_status"] == "waiting"
    assert paired["calculation"]["battery_feedback_w"] == 800
    assert paired["estimated_load_range_w"] == [800, 800]
    assert paired["charge_allowance_w"] == 3000
    assert paired["calculation"]["grid_consumer_w"] == 0
    assert "grid_consumer_suppressed" in paired["reasons"]
    assert paired["grid_consumer_pending"] is False
    assert paired["grid_consumer_offset_w"] == 500
    paused = next(d for d in decisions if "grid_meter_unavailable" in d["reasons"])
    assert paused["charge_allowance_w"] == 0 and paused["feedback_status"] == "fallback"
    assert paused["confirmed_action"] == "charge" and paused["desired_action"] == "idle"
    assert paused["calculation"]["meter_fallback_w"] == -3000
    assert paused["target_setpoint_w"] == 0


async def test_recovery_max_soc_and_confirmed_restart_timer(controller_hass, gx, writes):
    hass = controller_hass
    hass.states.async_set("sensor.spot", "5", {"unit_of_measurement": "ct/kWh"})
    await hass.config_entries.async_add(gx_entry(
        gx, epex_spot_entity="sensor.spot", binding={"settings": "0", "hub4": "0", "recovery": True},
    ))
    await action(hass, "start_recording")
    await set_mode(hass, "manual")
    await eventually(lambda: (RAM, 3000) in writes)
    for value in (95, 93, 92.9):
        await gx.control(soc=value)
        await eventually(lambda: hass.states.is_state("sensor.victron_charge_control_battery_soc", str(value)))
        assert hass.states.is_state(ACTION, "idle")
    decisions = [r["data"] for r in await saved_rows(hass) if r["kind"] == "decision"]
    assert any(d["demand"]["recovery_target"] == 95 and d["desired_action"] == "charge" for d in decisions)
    for value in (95, 93):
        paused = next(d for d in decisions if d["soc"] == value)
        assert paused["latches"]["charge_blocked_by_soc"]
        assert "max_soc" in paused["reasons"] and paused["desired_action"] == "idle"
    pending = next(d for d in decisions if d["soc"] == 92.9)
    assert pending["pending_action"] == pending["provisional_action"] == "charge"
    assert pending["pending_since"] and pending["confirmation_seconds"] == 30
    assert pending["desired_action"] == "idle" and "awaiting_confirmation" in pending["reasons"]


async def test_page_remembers_decision_time_and_revision_across_newer_settings(controller_hass, gx):
    hass = controller_hass
    await setup(hass, gx)
    await action(hass, "start_recording")
    await set_mode(hass, "force_charge")
    await hass.services.async_call("victron_charge_control", "set_blocked_charging_hours", {
        "hours": [3, 5, 6],
    }, blocking=True)
    session_id = (await action(hass, "stop_recording"))["session_id"]
    rows = await recording_rows(hass, session_id)
    changed = next(r for r in rows if r["kind"] == "settings" and "blocked_charging_hours" in r["data"]["changes"])
    before = next(r for r in reversed(rows[:changed["sequence"]]) if r["kind"] == "decision")
    page = (await websocket(
        hass, "recording_details", session_id=session_id, offset=changed["sequence"], limit=1
    ))["result"]
    assert page["preceding_decision"] == before
    assert page["preceding_decision"]["timestamp"] != changed["timestamp"]
    revision = before["data"]["revision"]
    assert page["revisions"][revision]["values"]["blocked_charging_hours"] != [3, 5, 6]
    assert changed["data"]["revision"] != revision


async def test_auto_decision_refers_to_the_prices_used_before_refresh(controller_hass, gx):
    hass = controller_hass
    await setup(hass, gx)
    await action(hass, "start_recording")
    await switch(hass, "relative_auto_mode", True)
    publish_intervals(hass, "sensor.private_price")
    await set_mode(hass, "auto")
    rows = await saved_rows(hass)
    decision = next(r["data"] for r in rows if r["kind"] == "decision" and r["data"]["demand"]["mode"] == "auto")
    revision = next(r["data"] for r in rows if r["kind"] == "settings" and r["data"]["revision"] == decision["revision"])
    planner = revision["values"]["last_auto_plan"]
    assert [item["price_ct_per_kwh"] for item in planner["buy"]] == [5, 15]
    assert planner["buy_threshold_ct_per_kwh"] == 5
    assert planner["sell_threshold_ct_per_kwh"] == 25


async def test_battery_only_feedback_does_not_invent_a_meter_reading(controller_hass, gx, writes):
    hass = controller_hass
    await gx.control(battery=2500)
    await setup(hass, gx)
    await switch(hass, "battery_power_control", True)
    await hass.services.async_call("victron_charge_control", "set_hour_action", {
        "hour": dt_util.now().hour, "action": "charge",
    }, blocking=True)
    await action(hass, "start_recording")
    await set_mode(hass, "manual")
    await wait_for_write(writes, RAM, 3000)
    await asyncio.sleep(5.1)
    await gx.control(battery=2500)
    await wait_for_write(writes, RAM, 3500)
    rows = await saved_rows(hass)
    active = next(r["data"] for r in rows if r["kind"] == "decision" and r["data"]["feedback_status"] == "active")
    assert active["feedback_source"] == "battery_only" and active["battery_w"] == 2500
    assert active["feedback_grid_w"] is None and active["grid_age_seconds"] is None
