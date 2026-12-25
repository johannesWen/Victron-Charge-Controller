"""Operator status and downloadable evidence through HA and the simulated GX."""

from datetime import datetime
import json

import pytest

from dev.gx.tests.test_protocol import eventually

from .test_gx_actions import OPTIMIZED, set_mode, status
from .test_gx_flow import controller_hass as controller_hass, gx as gx, gx_entry


@pytest.fixture
async def installation(gx, controller_hass):
    hass = controller_hass
    hass.states.async_set("sensor.private_tariff_27b", "5", {"unit_of_measurement": "ct/kWh"})
    entry = gx_entry(
        gx, binding={"settings": "0", "hub4": "0", "grid_source": "meter", "meter": "30"},
        epex_spot_entity="sensor.private_tariff_27b", https_pin="pairing_pin_784",
    )
    await hass.config_entries.async_add(entry)
    return entry


def assert_redacted(report, entry):
    serialized = json.dumps(report, allow_nan=False)
    for key in ("host", "username", "password", "installation_id", "mqtt_pin", "https_pin", "epex_spot_entity"):
        assert entry.data[key] not in serialized
    assert entry.entry_id not in serialized
    assert "system/0/" not in serialized


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_status_distinguishes_settings_commands_observations_and_measurements(
    gx, controller_hass, installation,
):
    hass = controller_hass
    await hass.services.async_call("number", "set_value", {
        "entity_id": "number.victron_charge_control_charge_power", "value": 6500,
    }, blocking=True)
    await set_mode(hass, "force_charge")
    await eventually(lambda: installation.runtime_data.status.readings["ram"].value == 5000)
    await gx.control(grid=-32, battery=410)
    await eventually(lambda: installation.runtime_data.status.grid_power.value == -32)
    result = await status(hass)
    assert result["connected"]
    assert result["channels"] == {"hub": True, "observer": True}
    assert datetime.fromisoformat(result["last_communication"]).tzinfo
    assert result["settings"]["charge_power"] == 6500
    assert result["commands"]["ram"]["state"] == "confirmed"
    assert result["commands"]["ram"]["requested"] == result["commands"]["ram"]["value"] == 5000
    assert {"session", "instance"}.isdisjoint(result["commands"]["ram"])
    assert result["observed"]["ram"] == 5000
    assert result["observed"]["permanent"] == 0
    assert result["measured"]["battery_power"] == 410
    assert result["measured"]["grid_power"] == -32
    assert 0 <= result["ages"]["ram"] <= 2
    assert result["capabilities"]["active_limit"] == "missing"
    assert "active_limit" in result["missing"]
    assert_redacted(result, installation)
