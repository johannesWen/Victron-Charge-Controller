"""Operator status and downloadable evidence through HA and the simulated GX."""

from datetime import datetime
import asyncio
import json
import logging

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


def websocket_status(hass, *, active=True, read=True, **extra):
    from unittest.mock import MagicMock
    from homeassistant.components.websocket_api import ActiveConnection

    messages = []
    user = MagicMock(is_admin=False, is_active=active)
    user.permissions.access_all_entities.return_value = read
    connection = ActiveConnection(MagicMock(), hass, messages.append, user, None, None)
    connection.async_handle({"id": 1, "type": "victron_charge_control/gx_control_status", **extra})
    response = messages[-1]
    return json.loads(response) if isinstance(response, (str, bytes)) else response


async def test_read_only_ws_obeys_permissions_returns_safe_status_and_stays_registered(
    installation, controller_hass, gx,
):
    from dev.gx.tests.test_protocol import traffic

    hass = controller_hass
    assert websocket_status(hass, active=False)["error"]["code"] == "unauthorized"
    assert websocket_status(hass, read=False)["error"]["code"] == "unauthorized"
    assert websocket_status(hass, mode="manual")["error"]["code"] == "invalid_format"
    payload = websocket_status(hass)["result"]
    action = await status(hass)
    for key in ("measured", "observed", "commands", "capabilities", "cleanup", "reason"):
        assert payload[key] == action[key]
    assert_redacted(payload, installation)
    assert not any(path.startswith("W/") for _, path in traffic(gx))
    assert await hass.config_entries.async_unload(installation.entry_id)
    assert websocket_status(hass)["error"]["code"] == "not_found"


@pytest.mark.parametrize("gx", [{"reports": {**OPTIMIZED, "platform/0/ProductName": "Cerbo GX"}}], indirect=True)
async def test_download_build_capabilities_and_disconnect_evidence(installation, controller_hass, gx):
    from importlib.metadata import version
    from custom_components.victron_charge_control.diagnostics import async_get_config_entry_diagnostics
    from dev.gx.tests.test_protocol import drop, writer_id

    hass = controller_hass
    report = await async_get_config_entry_diagnostics(hass, installation)
    assert_redacted(report, installation)
    assert report["model"] == "Cerbo GX"
    assert report["firmware"] == "v3.85"
    assert report["build"]["version"]
    assert len(report["build"]["sha256"]) == 64
    for library in ("paho-mqtt", "victron-mqtt"):
        assert report["libraries"][library] == version(library)
    assert report["counters"]["reports"] > 0
    assert report["counters"]["connections"] == 1
    assert report["status"]["measured"]["soc"] == 65
    assert report["status"]["capabilities"]["ram"] == "inactive"

    await drop(gx, writer_id(gx))
    await eventually(lambda: not websocket_status(hass)["result"]["connected"])
    await eventually(lambda: not websocket_status(hass)["result"]["channels"]["observer"])
    stopped = await async_get_config_entry_diagnostics(hass, installation)
    assert not stopped["status"]["channels"]["hub"]
    assert stopped["status"]["measured"]["soc"] is None
    assert stopped["status"]["last_communication"]
    assert stopped["model"] == "Cerbo GX"
    assert stopped["counters"]["disconnects"] == 1
    assert stopped["last_error"] == "hub_disconnected"
    assert_redacted(stopped, installation)


@pytest.mark.parametrize("gx", [{"reports": {"platform/0/ProductName": "sensor.private_tariff_27b"}}], indirect=True)
async def test_device_strings_and_log_records_are_private(gx, controller_hass, caplog):
    from custom_components.victron_charge_control.diagnostics import async_get_config_entry_diagnostics

    hass = controller_hass
    caplog.set_level(logging.DEBUG, logger="victron_mqtt")
    await gx.control(firmware="v3.85~N/aabbccddeeff/private_topic")
    entry = gx_entry(gx, https_pin="pairing_pin_784", epex_spot_entity="sensor.private_tariff_27b")
    await hass.config_entries.async_add(entry)
    report = await async_get_config_entry_diagnostics(hass, entry)
    assert report["firmware"] == "v3.85"
    assert report["model"] == "Unknown"
    assert_redacted(report, entry)
    assert_redacted([r.getMessage() for r in caplog.records if r.name.startswith("victron_mqtt")], entry)


@pytest.mark.parametrize("nested", [False, True])
async def test_auth_failure_and_nested_hub_errors_do_not_surface_secrets(
    controller_hass, gx, nested, caplog, monkeypatch,
):
    from victron_mqtt import AuthenticationError, Hub
    from custom_components.victron_charge_control.diagnostics import async_get_config_entry_diagnostics

    hass = controller_hass
    caplog.set_level(logging.DEBUG, logger="victron_mqtt")
    caplog.set_level(logging.DEBUG, logger="custom_components.victron_charge_control")
    entry = gx_entry(
        gx, https_pin="pairing_pin_784", epex_spot_entity="sensor.private_tariff_27b",
        password=gx.password if nested else "revoked_pass_421",
    )
    if nested:
        async def refused(self):
            try:
                raise ValueError(f"N/aabbccddeeff/private_topic {self.host} {self.password}")
            except ValueError as cause:
                logging.getLogger("victron_mqtt.hub").exception("pairing_pin_784")
                raise AuthenticationError("nested_token_27") from cause

        monkeypatch.setattr(Hub, "connect", refused)
    await hass.config_entries.async_add(entry)
    await hass.async_block_till_done()
    response = websocket_status(hass)
    assert response["error"]["code"] == "not_found"
    report = await async_get_config_entry_diagnostics(hass, entry)
    assert_redacted([response, report], entry)
    assert "nested_token_27" not in json.dumps(report)
    for secret in ("nested_token_27", "pairing_pin_784", "private_topic", "aabbccddeeff", entry.data["password"]):
        assert secret not in caplog.text
    assert report["last_error"] == "authentication_or_trust"


async def test_nested_storage_error_keeps_credentials_out_of_loaded_interfaces(
    controller_hass, gx, caplog, monkeypatch,
):
    from homeassistant.helpers.storage import Store
    from custom_components.victron_charge_control.diagnostics import async_get_config_entry_diagnostics

    hass = controller_hass
    load = Store.async_load

    async def broken_store(store):
        if ".gx_control." not in store.key:
            return await load(store)
        try:
            raise OSError("sensor.private_tariff_27b pairing_pin_784")
        except OSError as cause:
            raise ValueError(f"{gx.password} nested_token_27") from cause

    monkeypatch.setattr(Store, "async_load", broken_store)
    entry = gx_entry(
        gx, https_pin="pairing_pin_784", epex_spot_entity="sensor.private_tariff_27b",
        binding={"hub4": "0", "settings": "0"},
    )
    await hass.config_entries.async_add(entry)
    result = websocket_status(hass)["result"]
    assert result["latched"] and result["stop_id"] is None
    report = await async_get_config_entry_diagnostics(hass, entry)
    assert report["status"]["reason"] == "Uncertain GX control storage"
    assert_redacted([result, report], entry)
    for secret in ("nested_token_27", "pairing_pin_784", "sensor.private_tariff_27b", gx.password):
        assert secret not in caplog.text


async def test_selected_external_meter_status_omits_reference_and_follows_availability(
    controller_hass, gx,
):
    hass = controller_hass
    meter = "sensor.private_meter_826"
    hass.states.async_set(meter, "-0.705", {"unit_of_measurement": "kW"})
    entry = gx_entry(
        gx, grid_power_entity=meter, epex_spot_entity="sensor.private_tariff_27b",
        binding={"hub4": "0", "settings": "0"},
    )
    await hass.config_entries.async_add(entry)
    result = websocket_status(hass)["result"]
    assert result["capabilities"]["grid_power"] == "valid"
    assert result["measured"]["grid_power"] == -705
    assert result["ages"]["grid_power"] >= 0
    assert meter not in json.dumps(result)
    hass.states.async_set(meter, "unavailable")
    unavailable = await status(hass)
    assert unavailable["capabilities"]["grid_power"] == "unavailable"
    assert unavailable["measured"]["grid_power"] is None


@pytest.mark.parametrize("valid", [True, False])
async def test_release_identity_is_limited_to_tag_and_commit(
    installation, controller_hass, monkeypatch, tmp_path, valid,
):
    from custom_components.victron_charge_control import diagnostics

    # Load the HA hook against a minimal local package, including untrusted metadata.
    monkeypatch.setattr(diagnostics, "__file__", str(tmp_path / "diagnostics.py"))
    (tmp_path / "manifest.json").write_text('{"version":"3.0.0"}')
    tag = "v3.0.0-rc.3" if valid else "v3.0.0-rc.3-pairing_pin_784"
    (tmp_path / "build.json").write_text(json.dumps({
        "tag": tag, "commit": "f" * 40, "ignored": "pairing_pin_784",
    }))
    result = await diagnostics.async_get_config_entry_diagnostics(controller_hass, installation)
    build = result["build"]
    assert_redacted(result, installation)
    assert build["version"] == "3.0.0"
    if valid:
        assert build["tag"] == tag
        assert build["commit"] == "f" * 40
    else:
        assert "tag" not in build and "commit" not in build


@pytest.mark.parametrize("level", [logging.WARNING, logging.DEBUG])
async def test_malformed_hub_payload_stays_private_at_any_log_level(gx, controller_hass, caplog, level):
    from dev.gx.tests.test_protocol import connection

    caplog.set_level(level, logger="victron_mqtt")
    entry = gx_entry(gx)
    await controller_hass.config_entries.async_add(entry)
    secret = "sensor.private_tariff_27b"
    async with connection(gx, "test-malformed-payload") as publisher:
        publisher.publish("N/aabbccddeeff/full_publish_completed", secret)
        await asyncio.sleep(0.2)
    logging.getLogger("victron_mqtt.hub").warning("Unrelated Hub warning")
    assert "Unrelated Hub warning" in caplog.text
    assert secret not in caplog.text


async def test_unknown_hub_echo_format_cannot_leak_or_start_a_writer(gx, controller_hass, monkeypatch, caplog):
    from victron_mqtt import Hub
    from dev.gx.tests.test_protocol import traffic
    from custom_components.victron_charge_control.diagnostics import async_get_config_entry_diagnostics

    monkeypatch.setattr(Hub, "generate_keepalive_options", lambda self, force: "private_echo_845")
    entry = gx_entry(gx)
    await controller_hass.config_entries.async_add(entry)
    report = await async_get_config_entry_diagnostics(controller_hass, entry)
    assert report["last_error"] == "connection_failed"
    assert "private_echo_845" not in caplog.text
    assert not any(sender.startswith("victron_mqtt-") for sender, _ in traffic(gx))


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_offline_reload_retains_target_matched_watchdog_and_cleanup(installation, controller_hass, gx):
    from custom_components.victron_charge_control.diagnostics import async_get_config_entry_diagnostics

    hass = controller_hass
    await set_mode(hass, "manual")
    await eventually(lambda: websocket_status(hass)["result"]["observed"]["ram"] == 0)
    await gx.control(mqtt_outage=True)
    await eventually(lambda: websocket_status(hass)["result"]["latched"])
    before = await status(hass)
    assert before["cleanup"] == ["permanent", "ram"]
    await hass.config_entries.async_reload(installation.entry_id)
    report = await async_get_config_entry_diagnostics(hass, installation)
    assert report["last_error"] == "connection_failed"
    assert report["status"]["last_watchdog"] == before["last_watchdog"]
    assert report["status"]["cleanup"] == before["cleanup"]
    assert not report["status"]["connected"]
    assert report["status"]["measured"]["soc"] is None
    assert_redacted(report, installation)
    hass.config_entries.async_update_entry(installation, data={
        **installation.data, "binding": {**installation.data["binding"], "hub4": "3"},
    })
    replaced = await async_get_config_entry_diagnostics(hass, installation)
    assert not replaced["status"] or not replaced["status"]["last_watchdog"]


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_failed_ram_command_survives_cleanup_and_reload(installation, controller_hass, gx):
    from custom_components.victron_charge_control.diagnostics import async_get_config_entry_diagnostics

    hass = controller_hass
    await set_mode(hass, "manual")
    await eventually(lambda: websocket_status(hass)["result"]["observed"]["ram"] == 0)
    await gx.control(write_mode="reject")
    await set_mode(hass, "force_charge")
    async with asyncio.timeout(12):
        while not (await status(hass))["latched"]:
            await asyncio.sleep(0.1)
    stopped = await status(hass)
    assert stopped["commands"]["ram"]["value"] == 0
    event = stopped["last_watchdog"]
    failed = event["command"]
    assert failed["role"] == "ram"
    assert failed["state"] == "mismatch"
    assert failed["requested"] == failed["value"] == 3000
    assert failed["observation"]["value"] == 0
    assert failed["observation"]["state"] == "valid"
    assert 0 <= failed["observation"]["age"] < 3
    assert websocket_status(hass)["result"]["last_watchdog"] == event
    await gx.control(write_mode="normal")
    assert await hass.config_entries.async_reload(installation.entry_id)
    report = await async_get_config_entry_diagnostics(hass, installation)
    assert report["status"]["last_watchdog"] == event
    assert_redacted(report, installation)

    # A hand-edited history must never turn into raw diagnostic output.
    from homeassistant.helpers.storage import Store
    from custom_components.victron_charge_control.const import DOMAIN

    assert await hass.config_entries.async_unload(installation.entry_id)
    store = Store(hass, 1, f"{DOMAIN}.gx_control.{installation.entry_id}")
    record = await store.async_load()
    record["state"]["last_watchdog"]["command"]["observation"]["value"] = "sensor.private_tariff_27b"
    await store.async_save(record)
    assert await hass.config_entries.async_setup(installation.entry_id)
    sanitized = websocket_status(hass)["result"]
    assert sanitized["last_watchdog"]["reason"] == event["reason"]
    assert "command" not in sanitized["last_watchdog"]
    assert_redacted(sanitized, installation)
