"""Inspect a recording through the admin card API with an isolated, simulated GX."""

import asyncio
from datetime import datetime
import json
from pathlib import Path
from time import time
from unittest.mock import patch

import pytest

from dev.gx.tests.test_protocol import RAM, connection, eventually, traffic

from .test_gx_actions import OPTIMIZED, set_mode, status
from .test_gx_flow import controller_hass as controller_hass, gx as gx, gx_entry
from .test_gx_replay import switch, writes as writes
from .test_recording import action, recording_rows, websocket


async def setup(hass, gx, source="phases", **inputs):
    hass.states.async_set("sensor.private_price", "5", {"unit_of_measurement": "ct/kWh"})
    entry = gx_entry(
        gx, epex_spot_entity="sensor.private_price", **inputs,
        binding={"settings": "0", "hub4": "0", "meter": "30", "grid_source": source, "phase_count": "3"},
    )
    await hass.config_entries.async_add(entry)
    return entry


async def saved_rows(hass):
    saved = await action(hass, "stop_recording")
    return await recording_rows(hass, saved["session_id"])


@pytest.mark.parametrize("gx", [{"reports": {
    **OPTIMIZED,
    "settings/0/Settings/CGwacs/BatteryLife/MinimumSocLimit": 22,
    "system/0/Control/ActiveSocLimit": 24.5,
    "grid/30/Ac/Energy/Forward": 540.5,
    "grid/30/Ac/Energy/Reverse": 11,
    "grid/99/Ac/Power": 987654,
}}], indirect=True)
async def test_baseline_includes_selected_sources_and_real_zero_while_off(controller_hass, gx):
    hass = controller_hass
    entry = await setup(hass, gx)
    await action(hass, "start_recording")
    async with connection(gx, "unselected-meter") as publisher:
        publisher.publish("N/aabbccddeeff/grid/99/Ac/Power", '{"value":987654}')
        publisher.publish("N/aabbccddeeff/system/0/Dc/Battery/Soc", '{"value":61}')
        await eventually(lambda: hass.states.is_state("sensor.victron_charge_control_battery_soc", "61"))
    rows = await saved_rows(hass)
    assert rows[0]["kind"] == "baseline"
    data = rows[0]["data"]
    for role, value in {
        "mode": "off", "soc": 65, "minimum_soc": 22, "active_limit": 24.5,
        "battery_power": 0, "grid_source": "phases", "phase_count": 3, "phases": 3,
        "L1": 100, "L2": 100, "L3": 100, "grid_power": 300, "meter_power": 300,
        "import": 540.5, "export": 11, "feed_in": -1, "guards_clear": True,
        "hub_connected": True, "observer_connected": True,
    }.items():
        assert data[role]["state"] == "valid"
        assert data[role]["value"] == value
    assert data["soc"]["unit"] == "%"
    assert data["grid_power"]["unit"] == "W"
    assert data["import"]["unit"] == "kWh"
    assert data["battery_power"]["source"] == "gx"
    assert data["battery_power"]["age_seconds"] >= 0
    assert data["battery_power"]["reported_at"] is None
    assert datetime.fromisoformat(data["battery_power"]["received_at"]).utcoffset().total_seconds() == 0
    assert data["ram"]["state"] == "inactive" and data["ram"]["value"] is None
    for role in ("solar_surplus", "grid_consumer_power"):
        assert data[role]["state"] == "inactive" and data[role]["value"] is None
    assert data["acquired"]["state"] == "missing" and data["acquired"]["value"] is None
    for private in (gx.password, entry.entry_id, "127.0.0.1", "private_", "aabbccddeeff",
                    entry.data["mqtt_pin"], "\"value\": 987654", "system/0"):
        assert private not in json.dumps(rows)


def changes(rows, role):
    return [row["data"][role] for row in rows if row["kind"] == "change" and role in row["data"]]


async def test_ordered_repeats_and_phase_loss_between_samples(controller_hass, gx):
    hass = controller_hass
    await setup(hass, gx)
    await action(hass, "start_recording", profile="long_term")
    await gx.control(battery=-101, grid=-900)
    await gx.control(battery=-101, phase_loss=True)
    await gx.control(battery=42, sample="malformed")
    await gx.control(soc=61)
    await eventually(lambda: hass.states.is_state("sensor.victron_charge_control_battery_soc", "61"))
    rows = await saved_rows(hass)
    battery = changes(rows, "battery_power")
    assert [item["value"] for item in battery] == [-101, -101, 42]
    assert battery[0]["received_at"] < battery[1]["received_at"]
    assert changes(rows, "L2")[-1]["state"] == "removed"
    grid = changes(rows, "grid_power")
    assert any(item["value"] == -900 for item in grid)
    assert grid[-1]["value"] is None and grid[-1]["state"] == "removed"
    assert changes(rows, "meter_power")[-1]["value"] == -900
    assert [item["state"] for item in changes(rows, "soc")] == ["invalid", "valid"]


async def test_external_inputs_report_quality_and_repeats_without_private_data(controller_hass, gx):
    hass = controller_hass
    grid, load = "sensor.private_meter", "sensor.private_load"
    kw = {"unit_of_measurement": "kW", "friendly_name": "private name", "error": "secret message"}
    with patch("time.time", return_value=time() - 180):
        hass.states.async_set(grid, "1.5", kw)
    hass.states.async_set(load, "0.5", kw)
    hass.states.async_set("sensor.private_solar", "1200", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.private_kwh", "12", {"unit_of_measurement": "kWh"})
    await setup(hass, gx, "external", grid_power_entity=grid, grid_consumer_entity=load,
                solar_surplus_entity="sensor.private_solar", grid_consumption_entity="sensor.private_kwh")
    await action(hass, "start_recording", profile="long_term")
    hass.states.async_set(grid, "-0.2", kw)
    hass.states.async_set(grid, "-0.2", kw)
    hass.states.async_set(grid, "unavailable")
    hass.states.async_set(grid, "private text", kw)
    hass.states.async_set(grid, "1234", {"unit_of_measurement": "private unit"})
    hass.states.async_set(grid, "inf", kw)
    hass.states.async_remove(grid)
    await hass.async_block_till_done()
    rows = await saved_rows(hass)
    data = rows[0]["data"]
    assert data["grid_source"]["value"] == "external"
    assert data["grid_power"]["state"] == "stale"
    assert data["grid_power"]["value"] is None
    assert data["grid_power"]["age_seconds"] >= 180
    assert data["grid_consumer_power"]["value"] == 500
    assert data["solar_surplus"]["value"] == 1200
    assert data["import"]["source"] == "ha" and data["import"]["value"] == 12
    reports = changes(rows, "grid_power")
    assert [item["state"] for item in reports] == [
        "valid", "valid", "unavailable", "invalid", "invalid", "invalid", "removed",
    ]
    assert [item["value"] for item in reports] == [-200, -200, None, None, None, None, None]
    assert reports[0]["reported_at"] < reports[1]["reported_at"]
    assert reports[1]["reported_at"] == reports[1]["received_at"]
    assert "private" not in json.dumps(rows) and "secret" not in json.dumps(rows)


async def test_cached_forecast_and_accumulated_energy_changes(controller_hass, gx, monkeypatch):
    hass = controller_hass
    monkeypatch.setenv("VICTRON_DEV_FORECAST", "1")
    monkeypatch.delenv("SOLCAST_API_KEY", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "dev"))
    solar, energy = "sensor.private_solar", "sensor.private_import"
    hass.states.async_set(solar, "1100", {"unit_of_measurement": "W"})
    hass.states.async_set(energy, "23", {"unit_of_measurement": "kWh"})
    await setup(hass, gx, "meter", solar_surplus_entity=solar, grid_consumption_entity=energy)
    await eventually(lambda: hass.states.is_state("sensor.victron_charge_control_solar_forecast_status", "ready"))
    await action(hass, "start_recording", profile="long_term")
    hass.states.async_set(energy, "25", {"unit_of_measurement": "kWh"})
    await eventually(lambda: float(hass.states.get("sensor.victron_charge_control_grid_energy_import").state) == 2)
    rows = await saved_rows(hass)
    data = rows[0]["data"]
    assert data["forecast_status"]["value"] == "ready"
    assert data["pv_forecast"]["unit"] == "W" and data["pv_forecast"]["value"] >= 0
    assert data["pv_forecast"]["reported_at"] and data["pv_forecast"]["age_seconds"] >= 0
    assert data["grid_source"]["value"] == "meter" and data["grid_power"]["value"] == 300
    assert data["phase_count"]["value"] is None
    assert data["solar_surplus_mean"]["value"] == 1100
    assert data["feedback_status"]["value"] == "disabled"
    assert data["feedback_source"]["state"] == "inactive"
    assert data["grid_energy_revenue"]["value"] == data["grid_energy_export"]["value"] == 0
    assert data["buy_price"]["unit"] == data["sell_price"]["unit"] == "EUR/kWh"
    assert data["buy_price"]["value"] == 0.05
    assert changes(rows, "grid_energy_import")[-1]["value"] == 2
    assert changes(rows, "grid_energy_cost")[-1]["value"] == pytest.approx(0.10)


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_offline_samples_keep_external_readings_and_show_channel_loss(controller_hass, gx):
    hass = controller_hass
    connected = "binary_sensor.victron_charge_control_gx_connection"
    grid = "sensor.private_meter"
    hass.states.async_set(grid, "0", {"unit_of_measurement": "W"})
    await setup(hass, gx, "external", grid_power_entity=grid)
    await action(hass, "start_recording")
    await gx.control(mqtt_outage=True)
    await eventually(lambda: hass.states.is_state(connected, "off"))
    hass.states.async_set(grid, "17", {"unit_of_measurement": "W"})
    await asyncio.sleep(1.1)
    await gx.control(mqtt_outage=False)
    await eventually(lambda: hass.states.is_state(connected, "on"))
    rows = await saved_rows(hass)
    assert [item["value"] for item in changes(rows, "gx_connected")] == [False, True]
    assert any(item["state"] == "disconnected" for item in changes(rows, "soc"))
    data = next(row["data"] for row in rows if row["kind"] == "sample" and not row["data"]["gx_connected"]["value"])
    assert data["soc"]["state"] == "disconnected" and data["soc"]["value"] is None
    assert data["grid_power"]["value"] == 17
    assert data["last_communication"]["value"]
    assert not data["hub_connected"]["value"] and not data["observer_connected"]["value"]


@pytest.mark.parametrize("gx", [{"reports": {
    **OPTIMIZED, "settings/0/Settings/CGwacs/AcPowerSetPoint": 0,
}}], indirect=True)
async def test_recording_preserves_broker_traffic_and_soc_cutoff(controller_hass, gx, writes):
    hass = controller_hass
    pair = {"battery": 2500, "grid": 2500}
    await gx.control(**pair)
    entry = await setup(hass, gx, "meter")

    async def cycle(record):
        await switch(hass, "battery_power_control", True)
        before = len(traffic(gx))
        marker = len(gx.trace)
        writes.clear()
        if record:
            await action(hass, "start_recording")
        await set_mode(hass, "force_charge")
        await eventually(lambda: (RAM, 3000) in writes)
        # Observe both the scheduled refresh and a fresh, settled feedback pair.
        async with asyncio.timeout(8):
            while writes.count((RAM, 3000)) < 2:
                await asyncio.sleep(0.01)
        await gx.control(**pair)
        switch_id = "switch.victron_charge_control_battery_power_control"
        await eventually(lambda: hass.states.get(switch_id).attributes.get("feedback_status") == "active")
        # A newer pair before the next feedback interval is visible but not accepted.
        await gx.control(grid=2300, battery=2200)
        await eventually(lambda: hass.states.is_state("sensor.victron_charge_control_battery_power", "2200"))
        await asyncio.sleep(1.1)
        await gx.control(soc=95)
        await eventually(lambda: (RAM, 0) in writes)
        async with asyncio.timeout(3):
            while (await status(hass))["commands"]["ram"]["state"] != "confirmed":
                await asyncio.sleep(0.01)
        await eventually(lambda: hass.states.is_state("sensor.victron_charge_control_desired_action", "idle"))
        await set_mode(hass, "off")
        await eventually(lambda: writes.count((RAM, 0)) == 2)
        async with asyncio.timeout(3):
            while (await status(hass))["cleanup"]:
                await asyncio.sleep(0.01)
        assert (await status(hass))["mode"] == "off"
        if record:
            rows = await saved_rows(hass)
            assert any(item["value"] == "grid_and_battery" for item in changes(rows, "feedback_source"))
            assert any(item["value"] == "active" for item in changes(rows, "feedback_status"))
            assert [item["value"] for item in changes(rows, "mode")] == ["force_charge", "off"]
            assert any(item["value"] == 2500 for item in changes(rows, "grid_power"))
            sample = next(row["data"] for row in rows
                          if row["kind"] == "sample" and row["data"]["battery_power"]["value"] == 2200)
            for role in ("grid_power", "battery_power"):
                accepted = sample[f"feedback_{role}"]
                assert accepted["value"] == 2500 and accepted["unit"] == "W"
                assert accepted["received_at"] < sample[role]["received_at"]
                assert any(item["received_at"] == accepted["received_at"] for item in changes(rows, role))
        assert not any("Received SUBSCRIBE" in line for line in gx.trace[marker:])
        reads = [topic for _, topic in traffic(gx)[before:] if topic.startswith("R/")]
        assert reads and writes == [(RAM, 3000), (RAM, 3000), (RAM, 0), (RAM, 0)]
        return reads, writes.copy()

    disabled = await cycle(False)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await gx.control(soc=65, restart=True, **pair)
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert await cycle(True) == disabled


@pytest.mark.parametrize("gx", [{
    "omit": ["system/0/Dc/Battery/Soc"],
    "sync_reports": [("system/0/Dc/Battery/Soc", 65)],
}], indirect=True)
async def test_long_term_records_independent_input_expiry_and_recovery(controller_hass, gx):
    """The selected meter expires before SOC, both between periodic samples."""
    hass = controller_hass
    grid = "sensor.local_meter"
    watts = {"unit_of_measurement": "W"}
    with patch("time.time", return_value=time() - 112):
        hass.states.async_set(grid, "120", watts)
    await setup(hass, gx, "external", grid_power_entity=grid)
    await action(hass, "start_recording", profile="long_term")
    soc = "sensor.victron_charge_control_battery_soc"
    async with asyncio.timeout(23):
        while not hass.states.is_state(soc, "unavailable"):
            await asyncio.sleep(.1)
    hass.states.async_set(grid, "120", watts)
    await gx.control(soc=65)
    await eventually(lambda: hass.states.is_state(soc, "65"))
    rows = await saved_rows(hass)
    assert all(row["kind"] != "sample" for row in rows)
    for role, value in (("grid_power", 120), ("soc", 65)):
        assert rows[0]["data"][role]["state"] == "valid"
        reports = changes(rows, role)
        assert [item["state"] for item in reports[:2]] == ["stale", "valid"]
        assert [item["value"] for item in reports[:2]] == [None, value]


@pytest.mark.parametrize("gx", [{"sync_reports": [
    ("grid/30/Ac/Power", 111),
    ("system/0/Ac/Grid/L1/Power", 25),
]}], indirect=True)
@pytest.mark.parametrize("source", ["meter", "phases"])
async def test_reconnect_preserves_order_of_selected_grid_reports(controller_hass, gx, source):
    hass = controller_hass
    connected = "binary_sensor.victron_charge_control_gx_connection"
    await setup(hass, gx, source)
    await action(hass, "start_recording", profile="long_term")
    await gx.control(mqtt_outage=True)
    await eventually(lambda: hass.states.is_state(connected, "off"))
    await gx.control(mqtt_outage=False)
    await eventually(lambda: hass.states.is_state(connected, "on"))
    rows = await saved_rows(hass)
    if source == "meter":
        meter = [row["data"] for row in rows if row["data"].get("meter_power", {}).get("value") == 111]
        assert meter and meter[-1]["grid_power"] == meter[-1]["meter_power"]
    else:
        phase = next(row["data"] for row in rows if row["data"].get("L1", {}).get("value") == 25)
        assert phase.get("grid_power", {}).get("value") is None
        assert changes(rows, "grid_power")[-1]["value"] == 300


async def test_partial_registration_cleanup_and_retry(controller_hass, gx):
    hass = controller_hass
    source = "sensor.local_meter"
    watts = {"unit_of_measurement": "W"}
    hass.states.async_set(source, "100", watts)
    await setup(hass, gx, "external", grid_power_entity=source)
    with patch(
        "custom_components.victron_charge_control.measurements.async_track_state_report_event",
        side_effect=RuntimeError("private-error"),
    ):
        result = await websocket(hass, action="start")
        assert result["error"]["code"] == "recording_start_failed"
        assert "private-error" not in str(result)
    assert not (await action(hass, "recording_status"))["active"]
    await action(hass, "start_recording")
    hass.states.async_set(source, "101", watts)
    await hass.async_block_till_done()
    rows = await saved_rows(hass)
    assert [item["value"] for item in changes(rows, "grid_power")] == [101]
