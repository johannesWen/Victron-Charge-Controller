"""Inspect GX command and safety evidence through the authenticated card API."""

from datetime import datetime
import json

import pytest

from dev.gx.tests.test_protocol import RAM, connection, traffic

from .test_gx_actions import OPTIMIZED, set_mode
from .test_gx_flow import controller_hass as controller_hass, gx as gx
from .test_gx_replay import HOLD, start, switch, writes as writes
from .test_gx_stop_rehearsal import PERMANENT, wait_for_status
from .test_measurements import saved_rows
from .test_recording import action, websocket


pytestmark = pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)


def commands(rows, role, transition=None):
    return [
        row["data"] for row in rows
        if row["kind"] == "command" and row["data"]["role"] == role
        and (transition is None or row["data"]["transition"] == transition)
    ]


async def test_fast_writes_confirm_between_samples(controller_hass, gx, writes):
    hass = controller_hass
    await start(hass, gx)
    await switch(hass, "disable_discharge", True)
    started = await action(hass, "start_recording", profile="long_term")
    await set_mode(hass, "force_charge")
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == 3000 and s["observed"]["hold"] == 0)
    rows = await saved_rows(hass)
    assert not any(row["kind"] == "sample" for row in rows)
    assert sorted(writes) == sorted([(PERMANENT, 0), (RAM, 3000), (HOLD, 0)])
    decisions = {r["data"]["decision_id"]: r["data"] for r in rows if r["kind"] == "decision"}
    settings = {r["data"]["revision"]: r["data"]["values"] for r in rows if r["kind"] == "settings"}
    for role, expected in (("ram", 3000), ("hold", 0), ("permanent", 0)):
        [sent] = commands(rows, role, "sent")
        [confirmed] = commands(rows, role, "confirmed")
        assert sent["command_id"] == confirmed["command_id"]
        assert sent["decision_id"] == confirmed["decision_id"]
        decision = decisions[sent["decision_id"]]
        assert decision["target_setpoint_w"] == 3000
        assert settings[decision["revision"]]["control_mode"] == "force_charge"
        assert sent["requested"] == sent["effective"] == expected
        assert sent["device"]["step"] == (10 if role == "permanent" else 1)
        assert sent["observed"] is None
        assert confirmed["observed"]["value"] == expected
        assert confirmed["measured"]["battery_power"]["value"] == 0
        assert confirmed["measured"]["grid_power"]["value"] == 300
        assert 0 < confirmed["delay_seconds"] < 2
        assert datetime.fromisoformat(confirmed["observed"]["received_at"]) > datetime.fromisoformat(sent["sent_at"])
        for event in (sent, confirmed):
            page = (await websocket(
                hass, "recording_details", session_id=started["session_id"],
                offset=next(row["sequence"] for row in rows if row["data"] is event), limit=1,
            ))["result"]
            assert page["linked_decisions"][event["decision_id"]]["data"] == decision
            assert page["revisions"][decision["revision"]]["values"] == settings[decision["revision"]]
    assert commands(rows, "ram", "sent")[0]["device"]["maximum"] == 32767
    assert commands(rows, "ram", "blocked")[0]["reason"] == "Waiting for permanent Idle"
    for private in (gx.password, "aabbccddeeff", "hub4/", "settings/", "stop_id"):
        assert private not in json.dumps(rows)


async def test_verifications_and_refresh_before_watchdog(controller_hass, gx, writes):
    hass = controller_hass
    await start(hass, gx)
    await set_mode(hass, "manual")
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == 0)
    await action(hass, "start_recording", profile="long_term")
    await gx.control(write_mode="reject")
    await set_mode(hass, "force_charge")
    await wait_for_status(hass, lambda s: s["commands"]["ram"]["state"] == "mismatch")
    await gx.control(write_mode="timeout")
    stopped = await wait_for_status(hass, lambda s: s["latched"])
    await gx.control(write_mode="normal")
    rows = await saved_rows(hass)
    assert stopped["reason"] == "Two consecutive RAM verification failures"
    assert writes.count((RAM, 3000)) == 2
    [mismatch] = commands(rows, "ram", "mismatch")
    [timeout] = commands(rows, "ram", "timeout")
    assert mismatch["observed"]["value"] == 0 and timeout["observed"] is None
    assert mismatch["command_id"] != timeout["command_id"]
    assert timeout["refresh"] and not mismatch["refresh"]
    assert commands(rows, "ram", "readback")[0]["observed"]["value"] == 0
    assert commands(rows, "ram", "suppressed")[0]["reason"] == "Refresh not due"
    for failure in (mismatch, timeout):
        attempts = [item for item in commands(rows, "ram", "verify") if item["command_id"] == failure["command_id"]]
        assert [item["reads"] for item in attempts] == [1, 2]
        assert .5 <= attempts[0]["elapsed_seconds"] < 1
        assert 1.5 <= attempts[1]["elapsed_seconds"] < 2
        assert 2 <= failure["elapsed_seconds"] < 2.5
    assert 5 <= (datetime.fromisoformat(timeout["sent_at"]) - datetime.fromisoformat(mismatch["sent_at"])).total_seconds() < 6
    cleanup = commands(rows, "ram", "sent")[-1]
    assert cleanup["cleanup"] and cleanup["effective"] == 0 and cleanup["decision_id"] is None


def safety(rows):
    return [row["data"] for row in rows if row["kind"] == "safety"]


async def test_disconnect_and_guarded_reconnect_through_cleanup(controller_hass, gx, writes):
    hass = controller_hass
    await start(hass, gx)
    await action(hass, "start_recording", profile="long_term")
    await set_mode(hass, "force_charge")
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == 3000)
    await gx.control(mqtt_outage=True)
    stopped = await wait_for_status(hass, lambda s: s["latched"] and not s["connected"])
    assert (await action(hass, "recording_status"))["active"]
    await gx.control(dess=True, mqtt_outage=False)
    await wait_for_status(hass, lambda s: "Dynamic ESS enabled" in s["conflicts"])
    assert writes == [(PERMANENT, 0), (RAM, 3000)]
    await gx.control(dess=False)
    await wait_for_status(hass, lambda s: not s["cleanup"])
    rows = await saved_rows(hass)
    events = safety(rows)
    assert events[0]["mode"] == "off" and events[0]["connected"]
    offline = next(event for event in events if not event["connected"] and event["latched"])
    assert not all(offline["channels"].values())
    assert offline["last_communication"] and "soc" in offline["required_unavailable"]
    assert offline["cleanup"] == ["permanent", "ram"]
    assert offline["reason"] == stopped["reason"] == "GX connection lost"
    assert offline["previous_mode"] == "force_charge"
    assert any("Dynamic ESS enabled" in event["conflicts"] for event in events)
    assert events[-1]["latched"] and events[-1]["mode"] == "off"
    assert not events[-1]["cleanup"] and events[-1]["connected"]
    assert commands(rows, "ram", "confirmed")[-1]["cleanup"]
    assert stopped["stop_id"] not in json.dumps(rows)


async def test_superseded_command_cannot_claim_late_readback(controller_hass, gx, writes):
    hass = controller_hass
    await start(hass, gx)
    await action(hass, "start_recording", profile="long_term")
    await gx.control(write_mode="delay")
    await set_mode(hass, "force_charge")
    await wait_for_status(hass, lambda s: s["commands"].get("ram", {}).get("state") == "sent")
    await set_mode(hass, "manual")
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == 0)
    await set_mode(hass, "off")
    await wait_for_status(hass, lambda s: not s["cleanup"])
    rows = await saved_rows(hass)
    assert writes == [(PERMANENT, 0), (RAM, 3000), (RAM, 0), (RAM, 0)]
    first, second, cleanup = commands(rows, "ram", "sent")
    [superseded] = commands(rows, "ram", "superseded")
    assert superseded["command_id"] == first["command_id"]
    assert superseded["command_id"] != second["command_id"]
    assert first["command_id"] not in [item["command_id"] for item in commands(rows, "ram", "confirmed")]
    assert not cleanup["refresh"] and cleanup["cleanup"]


async def test_feed_in_and_pv_changes_include_effective_export_limit(controller_hass, gx):
    hass = controller_hass
    price = "sensor.sell"
    unit = {"unit_of_measurement": "ct/kWh"}
    hass.states.async_set(price, "5", unit)
    await start(hass, gx, epex_export_entity=price)
    await set_mode(hass, "manual")
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == 0)
    await set_mode(hass, "off")
    await wait_for_status(hass, lambda s: not s["cleanup"])
    await switch(hass, "grid_feed_in_control", True)
    await switch(hass, "control_dc_coupled_feed_in", True)
    await action(hass, "start_recording", profile="long_term")
    await set_mode(hass, "force_discharge")
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == -3000 and s["observed"]["dc_pv"] == 1)
    hass.states.async_set(price, "-1", unit)
    await wait_for_status(hass, lambda s: all(s["observed"][role] == 0 for role in ("feed_in", "dc_pv", "ram")))
    rows = await saved_rows(hass)
    assert rows[0]["data"]["feed_in"]["value"] == -1
    assert [item["effective"] for item in commands(rows, "feed_in", "confirmed")] == [5000, 0]
    assert [item["effective"] for item in commands(rows, "dc_pv", "confirmed")] == [1, 0]
    discharge = next(item for item in commands(rows, "ram", "sent") if item["effective"] == -3000)
    assert discharge["limits"]["feed_in"] == 5000
    matched = [item for item in commands(rows, "feed_in", "suppressed") if item["reason"] == "Already matched"]
    assert any(item["observed"]["value"] == item["effective"] == 5000 for item in matched)
    assert any(item["reason"] == "Waiting for verified feed-in" for item in commands(rows, "dc_pv", "suppressed"))


async def test_conflict_after_recording_starts_mid_control(controller_hass, gx):
    hass = controller_hass
    await start(hass, gx)
    await set_mode(hass, "manual")
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == 0)
    await action(hass, "start_recording", profile="long_term")
    async with connection(gx, "other-controller") as other:
        other.publish(f"W/aabbccddeeff/{RAM}", '{"value":450}')
        stopped = await wait_for_status(hass, lambda s: s["latched"] and s["conflict"])
    rows = await saved_rows(hass)
    [existing] = commands(rows, "ram", "existing")
    assert existing["decision_id"] is None and existing["effective"] == 0
    check = commands(rows, "ram", "ownership_check")[0]
    assert check["command_id"] == existing["command_id"] and check["observed"]["value"] == 450
    assert any(event["conflict"] and event["reason"] == stopped["reason"] for event in safety(rows))
    assert "other-controller" not in json.dumps(rows)
    assert not commands(rows, "ram", "sent")


async def test_required_input_loss_keeps_external_grid_evidence(controller_hass, gx):
    hass = controller_hass
    meter = "sensor.local_power"
    hass.states.async_set(meter, "0", {"unit_of_measurement": "W"})
    await start(hass, gx, grid_power_entity=meter)
    await action(hass, "start_recording", profile="long_term")
    await set_mode(hass, "force_charge")
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == 3000)
    await gx.control(lost_soc=True)
    await wait_for_status(hass, lambda s: s["latched"])
    await gx.control(lost_soc=False)
    await wait_for_status(hass, lambda s: not s["required_unavailable"] and not s["cleanup"])
    rows = await saved_rows(hass)
    assert any(event["required_unavailable"] == ["soc"] and event["reason"] == "Unavailable GX readings: soc"
               for event in safety(rows))
    confirmed = commands(rows, "ram", "confirmed")
    assert confirmed[0]["measured"]["grid_power"]["source"] == "ha"
    assert confirmed[0]["measured"]["grid_power"]["value"] == 0
    assert meter not in json.dumps(rows)


async def test_permanent_idle_request_retains_pre_step_value(controller_hass, gx, writes):
    hass = controller_hass
    await start(hass, gx)
    await hass.services.async_call("number", "set_value", {
        "entity_id": "number.victron_charge_control_idle_setpoint", "value": 37,
    }, blocking=True)
    await action(hass, "start_recording", profile="long_term")
    await set_mode(hass, "manual")
    await wait_for_status(hass, lambda s: s["observed"]["ram"] == 30)
    rows = await saved_rows(hass)
    [idle] = commands(rows, "permanent", "confirmed")
    assert idle["requested"] == 37 and idle["device"]["step"] == 10
    assert idle["effective"] == idle["observed"]["value"] == 30
    assert writes == [(PERMANENT, 30), (RAM, 30)]


async def test_late_idle_recheck_keeps_original_timeout(controller_hass, gx):
    hass = controller_hass
    await start(hass, gx)
    await action(hass, "start_recording", profile="long_term")
    await gx.control(write_mode="timeout")
    await set_mode(hass, "manual")
    await wait_for_status(hass, lambda s: s["commands"]["permanent"]["state"] == "timeout")
    await gx.control(write_mode="normal")
    before = len(traffic(gx))
    async with connection(gx, "late-setting") as publisher:
        publisher.publish(f"W/aabbccddeeff/{PERMANENT}", '{"value":0}')
        await wait_for_status(hass, lambda s: s["observed"]["ram"] == 0)
    assert sum(topic == f"R/aabbccddeeff/{PERMANENT}" for _, topic in traffic(gx)[before:]) == 1
    rows = await saved_rows(hass)
    timeout, recheck, observed = [
        item for item in commands(rows, "permanent")
        if item["transition"] in ("timeout", "recheck", "recheck_verified")
    ]
    assert timeout["transition"] == "timeout" and not timeout["observed"]
    assert recheck["transition"] == "recheck" and observed["transition"] == "recheck_verified"
    assert recheck["observed"]["received_at"] < observed["observed"]["received_at"]
    assert observed["state"] == "timeout" and observed["observed"]["value"] == 0
    assert timeout["command_id"] == recheck["command_id"] == observed["command_id"]
    assert not commands(rows, "permanent", "confirmed")
    assert all(item["command_id"] == timeout["command_id"] for item in commands(rows, "permanent", "suppressed"))
