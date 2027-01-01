"""GX connection, pairing and capability checks through Home Assistant."""

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from shutil import which
from types import MappingProxyType
from unittest.mock import patch

import pytest
from homeassistant import auth, loader
from homeassistant.bootstrap import async_load_base_functionality
from homeassistant.components import ssdp
from homeassistant.config_entries import ConfigEntries, ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import InvalidData
from homeassistant.helpers.service_info.ssdp import SsdpServiceInfo
from homeassistant.helpers.storage import Store
from homeassistant.helpers.translation import async_get_translations
from homeassistant.setup import async_setup_component

from custom_components.victron_charge_control.const import DOMAIN
from dev.gx.lab import fingerprint, simulator
from dev.gx.tests.test_protocol import connection, eventually, traffic

from .test_config_flow import flow_hass as flow_hass  # noqa: PLC0414


@pytest.fixture
async def controller_hass(tmp_path, unused_tcp_port):
    """Load real HA services and platforms with no Victron entities or devices."""
    async with controller_instance(tmp_path, unused_tcp_port) as hass:
        yield hass


@asynccontextmanager
async def controller_instance(tmp_path, unused_tcp_port):
    """Start a fresh HA instance, retaining the config directory across restarts."""
    components = tmp_path / "custom_components"
    if not components.exists():
        components.symlink_to(
            Path(__file__).resolve().parents[1] / "custom_components", target_is_directory=True
        )
    hass = HomeAssistant(str(tmp_path))
    hass.config.skip_pip = True
    loader.async_setup(hass)
    hass.config_entries = ConfigEntries(hass, {})
    await loader.async_get_custom_components(hass)
    assert await async_load_base_functionality(hass)
    hass.auth = await auth.auth_manager_from_config(hass, [], [])
    assert await async_setup_component(hass, "http", {
        "http": {"server_host": "127.0.0.1", "server_port": unused_tcp_port},
    })
    try:
        yield hass
    finally:
        for entry in hass.config_entries.async_entries(DOMAIN):
            if entry.state is ConfigEntryState.LOADED:
                assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_stop(force=True)


@pytest.fixture
async def gx(request):
    if not which("mosquitto") or not which("mosquitto_passwd"):
        pytest.skip("GX simulator requires Mosquitto")
    async with simulator(**getattr(request, "param", {})) as lab:
        yield lab


async def connect_gx(hass, gx, flow_id, **extra):
    """Authenticate with the simulated broker after entering the connection step."""
    manager = hass.config_entries.flow
    trust = await manager.async_configure(flow_id, {
        "host": "127.0.0.1", "port": gx.port, "security": "password", **extra,
    })
    assert trust["step_id"] == "trust"
    await manager.async_configure(flow_id, {})
    return await manager.async_configure(flow_id, {"username": gx.username, "password": gx.password})


async def finish_review(hass, flow_id, choices=None, **confirmation):
    manager = hass.config_entries.flow
    assert (await manager.async_configure(flow_id, choices or {}))["step_id"] == "prices"
    inputs = await manager.async_configure(flow_id, {"epex_spot_entity": "sensor.epex_spot"})
    assert inputs["step_id"] == "inputs"
    assert (await manager.async_configure(flow_id, {}))["step_id"] == "confirm"
    return await manager.async_configure(flow_id, confirmation)


async def test_manual_password_requires_mqtt_trust(flow_hass, gx):
    hass, _ = flow_hass
    manager = hass.config_entries.flow
    form = await manager.async_init(DOMAIN, context={"source": "user"})
    flow_id = form["flow_id"]
    trust = await manager.async_configure(
        flow_id,
        {
            "host": "127.0.0.1",
            "port": gx.port,
            "security": "password",
        },
    )
    assert trust["step_id"] == "trust"
    assert trust["description_placeholders"]["fingerprint"] == fingerprint(gx.mqtt_tls)
    assert trust["description_placeholders"]["protocol"] == "MQTT"
    credentials = await manager.async_configure(flow_id, {})
    assert credentials["step_id"] == "credentials"
    review = await manager.async_configure(
        flow_id,
        {
            "username": gx.username,
            "password": gx.password,
        },
    )
    assert review["step_id"] == "review"
    assert review["description_placeholders"]["installation_id"] == "aabbccddeeff"
    assert review["description_placeholders"]["firmware"] == "v3.85"
    assert gx.password not in str(review)
    assert not hass.config_entries.async_entries(DOMAIN)
    result = await finish_review(hass, flow_id)
    entry = result["result"]
    assert entry.unique_id == DOMAIN
    assert entry.data["installation_id"] == "aabbccddeeff"
    assert entry.data["mqtt_pin"] == fingerprint(gx.mqtt_tls)
    assert entry.data["password"] == gx.password
    assert entry.supports_options
    duplicate = await manager.async_init(DOMAIN, context={"source": "user"})
    assert duplicate["reason"] == "single_instance_allowed"
    assert entry.state.value == "loaded"
    client = entry.runtime_data
    assert client.snapshot is not None
    assert not any(path.startswith("W/") for _, path in traffic(gx))
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert client.snapshot is None


@pytest.mark.parametrize("reason", ["untrusted", "cannot_connect"])
async def test_mqtt_changes_after_trust_prompt_abort_setup(flow_hass, gx, reason, caplog):
    hass, _ = flow_hass
    manager = hass.config_entries.flow
    form = await manager.async_init(DOMAIN, context={"source": "user"})
    flow_id = form["flow_id"]
    trust = await manager.async_configure(flow_id, {
        "host": "127.0.0.1", "port": gx.port, "security": "password",
    })
    assert trust["step_id"] == "trust"
    if reason == "untrusted":
        await gx.rotate_mqtt_certificate()
    else:
        await gx.control(mqtt_outage=True)
    assert (await manager.async_configure(flow_id, {}))["step_id"] == "credentials"
    result = await manager.async_configure(flow_id, {"username": gx.username, "password": gx.password})
    assert result["reason"] == reason
    assert gx.password not in repr(result)
    assert gx.password not in caplog.text
    assert not hass.config_entries.async_entries(DOMAIN)
    assert not any(path.startswith("W/") for _, path in traffic(gx))


def discovery(gx, **properties):
    return SsdpServiceInfo(
        ssdp_usn="uuid:gx",
        ssdp_st="upnp:rootdevice",
        ssdp_location=f"https://{gx.host}/device.xml",
        upnp={"manufacturer": "Victron Energy", "X_MqttTokenPairing": "1", **properties},
    )


async def test_ssdp_pairing_separately_confirms_https_and_mqtt(controller_hass, gx, caplog):
    hass = controller_hass
    hass.states.async_set("sensor.epex_spot", "5", {"unit_of_measurement": "ct/kWh"})
    translations = await async_get_translations(hass, "en", "config", [DOMAIN])
    step = f"component.{DOMAIN}.config.step"
    manager = hass.config_entries.flow
    form = await manager.async_init(DOMAIN, context={"source": "ssdp"}, data=discovery(gx))
    flow_id = form["flow_id"]
    assert form["step_id"] == "connect"
    assert form["data_schema"]({}) == {"host": "127.0.0.1", "security": "pair"}
    form = await manager.async_configure(flow_id, {"port": gx.port})
    assert form["step_id"] == "pairing"
    pairing = translations[f"{step}.pairing.description"].format_map(form["description_placeholders"])
    assert "revocable" in pairing and "enable MQTT" in pairing and "paired devices" in pairing
    form = await manager.async_configure(flow_id, {"https_port": int(gx.host.split(":")[1])})
    assert form["description_placeholders"]["protocol"] == "HTTPS"
    assert form["description_placeholders"]["fingerprint"] == fingerprint(gx.https_tls)
    assert gx.pairing_requests == 0
    form = await manager.async_configure(flow_id, {})
    assert form["description_placeholders"]["protocol"] == "MQTT"
    assert form["description_placeholders"]["fingerprint"] == fingerprint(gx.mqtt_tls)
    assert gx.pairing_requests == 1
    form = await manager.async_configure(flow_id, {})
    assert form["step_id"] == "review"
    review = translations[f"{step}.review.description"].format_map(form["description_placeholders"])
    assert "capability check is read-only" in review
    assert "Setup only reads" not in review
    assert not any(path.startswith("W/") for _, path in traffic(gx))
    entry = (await finish_review(hass, flow_id))["result"]
    assert entry.data["https_pin"] == fingerprint(gx.https_tls)
    assert entry.data["mqtt_pin"] == fingerprint(gx.mqtt_tls)
    assert entry.data["security"] == "pair"
    assert entry.runtime_data.configured
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert gx.password not in caplog.text


def gx_entry(gx, **updates):
    return ConfigEntry(
        domain=DOMAIN,
        title="Victron Charge Control",
        options={},
        data={
            "host": "127.0.0.1",
            "port": gx.port,
            "security": "password",
            "username": gx.username,
            "password": gx.password,
            "mqtt_pin": fingerprint(gx.mqtt_tls),
            "installation_id": "aabbccddeeff",
            **updates,
        },
        version=1,
        minor_version=2,
        source="user",
        unique_id=DOMAIN,
        discovery_keys=MappingProxyType({}),
        subentries_data=None,
    )


async def test_revoked_credentials_trigger_reauth_for_same_entry(flow_hass, gx):
    hass, _ = flow_hass
    entry = gx_entry(gx, password="revoked-password")
    await hass.config_entries.async_add(entry)
    await hass.async_block_till_done()
    manager = hass.config_entries.flow
    (progress,) = manager.async_progress_by_handler(DOMAIN)
    assert progress["context"]["source"] == "reauth"
    flow_id = progress["flow_id"]
    assert progress["step_id"] == "reauth_confirm"
    await gx.control(mqtt_outage=True)
    retry = await manager.async_configure(flow_id, {})
    assert retry["step_id"] == "reauth_confirm"
    assert retry["errors"] == {"base": "cannot_connect"}
    await gx.control(mqtt_outage=False)
    form = await manager.async_configure(flow_id, {})
    assert form["step_id"] == "credentials"
    assert "revoked-password" not in repr(form)
    retry = await manager.async_configure(
        flow_id, {"username": gx.username, "password": "typo"}
    )
    assert retry["step_id"] == "credentials"
    assert retry["errors"] == {"base": "invalid_auth"}
    assert "typo" not in repr(retry)
    assert entry.data["password"] == "revoked-password"
    form = await manager.async_configure(
        flow_id, {"username": gx.username, "password": gx.password}
    )
    assert form["step_id"] == "review"
    result = await manager.async_configure(flow_id, {})
    assert result["reason"] == "reauth_successful"
    await hass.async_block_till_done()
    assert hass.config_entries.async_entries(DOMAIN) == [entry]
    assert entry.data["password"] == gx.password
    assert entry.state.value == "loaded"
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_broker_outage_then_changed_certificate_requires_reauth(flow_hass, gx, caplog):
    hass, _ = flow_hass
    entry = gx_entry(gx)
    await hass.config_entries.async_add(entry)
    assert entry.runtime_data.snapshot
    replacement = await gx.rotate_mqtt_certificate()
    await gx.control(mqtt_outage=True)
    await eventually(lambda: entry.runtime_data.last_error == "reconnect_failed")
    manager = hass.config_entries.flow
    assert not manager.async_progress_by_handler(DOMAIN)
    gx.mqtt_tls = replacement
    await gx.control(mqtt_outage=False)
    await eventually(lambda: manager.async_progress_by_handler(DOMAIN))
    (repair,) = manager.async_progress_by_handler(DOMAIN)
    assert repair["context"]["source"] == "reauth"
    assert repair["context"]["entry_id"] == entry.entry_id
    assert entry.runtime_data.last_error == "authentication_or_trust"
    assert entry.runtime_data.snapshot is None
    trust = await manager.async_configure(repair["flow_id"], {})
    assert trust["step_id"] == "trust"
    assert trust["description_placeholders"]["previous"] == entry.data["mqtt_pin"]
    assert trust["description_placeholders"]["fingerprint"] == fingerprint(replacement)
    assert gx.password not in caplog.text
    assert not any(path.startswith("W/") for _, path in traffic(gx))
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("installation_id", ["aabbccddeeff", "112233445566"])
async def test_reconfigure_checks_changed_certificate_and_bound_id(flow_hass, gx, installation_id):
    hass, _ = flow_hass
    entry = gx_entry(gx, host="127.0.0.2", installation_id=installation_id)
    await hass.config_entries.async_add(entry)
    await gx.rotate_mqtt_certificate()
    manager = hass.config_entries.flow
    form = await manager.async_init(
        DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    flow_id = form["flow_id"]
    assert form["step_id"] == "connect"
    form = await manager.async_configure(flow_id, {"host": "127.0.0.1"})
    assert form["step_id"] == "trust"
    assert form["description_placeholders"]["previous"] == fingerprint(gx.mqtt_tls)
    assert form["description_placeholders"]["fingerprint"] != entry.data["mqtt_pin"]
    assert entry.data["host"] == "127.0.0.2"
    assert (await manager.async_configure(flow_id))["step_id"] == "trust"
    form = await manager.async_configure(flow_id, {})
    if installation_id == "112233445566":
        assert form["reason"] == "wrong_installation"
        assert entry.data["host"] == "127.0.0.2"
        return
    assert form["step_id"] == "review"
    result = await finish_review(hass, flow_id)
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert entry.data["host"] == "127.0.0.1"
    assert entry.data["installation_id"] == installation_id
    assert entry.state.value == "loaded"
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.fixture
async def rejected_plaintext_login():
    received = []

    async def reject(reader, writer):
        received.append(await reader.read(1024))
        writer.write(b"\x20\x03\x00\x87\x00")  # MQTT 5 CONNACK, not authorized
        await writer.drain()
        writer.close()

    async with await asyncio.start_server(reject, "127.0.0.1", 0) as server:
        yield server.sockets[0].getsockname()[1], received


async def test_plaintext_is_explicit_and_never_sends_credentials(flow_hass, rejected_plaintext_login):
    hass, _ = flow_hass
    port, received = rejected_plaintext_login
    manager = hass.config_entries.flow
    form = await manager.async_init(DOMAIN, context={"source": "user"})
    flow_id = form["flow_id"]
    result = await manager.async_configure(
        flow_id, {"host": "127.0.0.1", "port": port, "security": "plaintext"}
    )
    assert result["reason"] == "invalid_auth"
    (packet,) = received
    assert packet[0] == 0x10 and packet[4:8] == b"MQTT"
    assert packet[9] & 0xC0 == 0


@pytest.mark.parametrize("mismatch", [None, "certificate", "installation", "plaintext"])
async def test_cached_ssdp_move_requires_trusted_certificate_and_installation(
    flow_hass,
    gx,
    mismatch,
):
    hass, _ = flow_hass
    hass.config.components.add("ssdp")
    listeners = []

    async def register(hass, callback, match_dict=None):
        listeners.append(callback)
        callback(discovery(gx), ssdp.SsdpChange.ALIVE)
        return lambda: listeners.remove(callback)

    changes = {"host": "127.0.0.2"}
    if mismatch == "certificate":
        changes["mqtt_pin"] = "0" * 64
    elif mismatch == "installation":
        changes["installation_id"] = "112233445566"
    elif mismatch == "plaintext":
        changes.update(security="plaintext", mqtt_pin=None, username=None, password=None)

    entry = gx_entry(gx, **changes)
    with patch.object(ssdp, "async_register_callback", register):
        await hass.config_entries.async_add(entry)
        await hass.async_block_till_done()
        if mismatch is None:
            assert entry.data["host"] == "127.0.0.1"
            assert entry.state.value == "loaded"
            assert listeners
        else:
            assert entry.data["host"] == "127.0.0.2"
        assert await hass.config_entries.async_unload(entry.entry_id)
        assert not listeners


@pytest.mark.parametrize("gx", [{"reports": {"system/0/Control/ScheduledCharge": 0}}], indirect=True)
async def test_live_ssdp_move_after_initial_cached_address_reload(flow_hass, gx):
    hass, _ = flow_hass
    hass.config.components.add("ssdp")
    listeners = []
    current = discovery(gx)

    async def register(hass, callback, match_dict=None):
        listeners.append(callback)
        callback(current, ssdp.SsdpChange.ALIVE)
        return lambda: listeners.remove(callback)

    entry = gx_entry(gx, host="127.0.0.2")
    with patch.object(ssdp, "async_register_callback", register):
        await hass.config_entries.async_add(entry)
        first = entry.runtime_data
        try:
            current.ssdp_location = "https://localhost/device.xml"
            listeners[0](current, ssdp.SsdpChange.UPDATE)
            await hass.async_block_till_done(wait_background_tasks=True)
            assert entry.data["host"] == "localhost"
            assert entry.data["runtime_guards"] == ["system/0/Control/ScheduledCharge"]
            assert entry.state.value == "loaded"
            assert first.snapshot is None
            assert entry.runtime_data.snapshot is not None
            # A callback from the previous load must not overwrite an in-flight edit.
            hass.config_entries.async_update_entry(entry, data={**entry.data, "host": "127.0.0.2"})
            listeners[0](current, ssdp.SsdpChange.UPDATE)
            await hass.async_block_till_done(wait_background_tasks=True)
            assert entry.data["host"] == "127.0.0.2"
        finally:
            assert await hass.config_entries.async_unload(entry.entry_id)
        assert not listeners


@pytest.mark.parametrize(("location", "mqtt"), [
    ("https://gx.local/device.xml", "0"),
    ("https://[bad/device.xml", "1"),
    ("https://user:secret@gx.local/device.xml", "1"),
])
async def test_invalid_ssdp_hint_never_offers_connection(flow_hass, location, mqtt):
    hass, _ = flow_hass
    info = SsdpServiceInfo(
        ssdp_usn="uuid:gx", ssdp_st="upnp:rootdevice", ssdp_location=location,
        upnp={"manufacturer": "Victron Energy", "X_MqttOnLan": mqtt},
    )
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "ssdp"}, data=info)
    assert result["reason"] == "invalid_discovery"
    assert "secret" not in repr(result)


async def test_mqtt_only_ssdp_requires_bare_host_and_valid_ports(flow_hass):
    hass, _ = flow_hass
    manager = hass.config_entries.flow
    info = SsdpServiceInfo(
        ssdp_usn="uuid:gx",
        ssdp_st="upnp:rootdevice",
        ssdp_location="http://gx.local/device.xml",
        upnp={"manufacturer": "Victron Energy", "X_MqttOnLan": "1"},
    )
    form = await manager.async_init(DOMAIN, context={"source": "ssdp"}, data=info)
    assert form["data_schema"]({}) == {"host": "gx.local", "security": "password"}
    for host in ("gx.local:8883", "user:password@gx.local", "https://gx.local", ""):
        result = await manager.async_configure(form["flow_id"], {"host": host})
        assert result["errors"] == {"host": "invalid_host"}
    for port in (0, 65536, True, 1.5):
        with pytest.raises(InvalidData):
            await manager.async_configure(form["flow_id"], {"port": port, "security": "pair"})


@pytest.mark.parametrize("gx", [
    {"reports": {"platform/0/Firmware/Installed/Version": "v3.49"}},
    {"omit": ["platform/0/Firmware/Installed/Version"]},
], indirect=True)
async def test_failed_validation_releases_both_clients_without_writes(flow_hass, gx):
    hass, _ = flow_hass
    manager = hass.config_entries.flow
    info = discovery(gx, X_MqttTokenPairing="0", X_MqttOnLan="1")
    form = await manager.async_init(DOMAIN, context={"source": "ssdp"}, data=info)
    flow_id = form["flow_id"]
    await manager.async_configure(flow_id, {"port": gx.port})
    await manager.async_configure(flow_id, {})
    result = await manager.async_configure(
        flow_id, {"username": gx.username, "password": gx.password}
    )
    assert result["reason"] == "unsupported_firmware"
    assert not hass.config_entries.async_entries(DOMAIN)
    for prefix in ("vcc-", "victron_mqtt-"):
        await eventually(lambda: any(
            line.startswith(f"Client {prefix}") and "disconnected" in line for line in gx.trace
        ))
    assert not any(path.startswith("W/") for _, path in traffic(gx))


async def test_reauth_recovers_after_pairing_window_closes(flow_hass, gx):
    hass, _ = flow_hass
    entry = gx_entry(
        gx, security="pair", pairing_id="vcc1", password="revoked",
        https_port=int(gx.host.split(":")[1]), https_pin=fingerprint(gx.https_tls),
    )
    await hass.config_entries.async_add(entry)
    await hass.async_block_till_done()
    manager = hass.config_entries.flow
    (progress,) = manager.async_progress_by_handler(DOMAIN)
    flow_id = progress["flow_id"]
    assert (await manager.async_configure(flow_id, {}))["step_id"] == "pairing"
    gx.pairing_open = False
    retry = await manager.async_configure(flow_id, {})
    assert retry["step_id"] == "pairing"
    assert retry["errors"] == {"base": "pairing_failed"}
    assert entry.data["password"] == "revoked"
    gx.pairing_open = True
    assert (await manager.async_configure(flow_id, {}))["step_id"] == "review"
    assert (await manager.async_configure(flow_id, {}))["reason"] == "reauth_successful"
    await hass.async_block_till_done()
    assert entry.state.value == "loaded"
    assert entry.data["pairing_id"] == "vcc1"
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_revoked_anonymous_access_can_upgrade_to_tls(flow_hass, gx, rejected_plaintext_login):
    hass, _ = flow_hass
    port, received = rejected_plaintext_login
    entry = gx_entry(gx, port=port, security="plaintext", username=None, password=None, mqtt_pin=None)
    await hass.config_entries.async_add(entry)
    await hass.async_block_till_done()
    manager = hass.config_entries.flow
    (progress,) = manager.async_progress_by_handler(DOMAIN)
    flow_id = progress["flow_id"]
    form = await manager.async_configure(flow_id, {})
    assert form["step_id"] == "connect"
    with pytest.raises(InvalidData):
        await manager.async_configure(flow_id, {"security": "plaintext"})
    trust = await manager.async_configure(flow_id, {"security": "password", "port": gx.port})
    assert trust["step_id"] == "trust"
    assert (await manager.async_configure(flow_id, {}))["step_id"] == "credentials"
    review = await manager.async_configure(
        flow_id, {"username": gx.username, "password": gx.password}
    )
    assert review["step_id"] == "review"
    assert (await manager.async_configure(flow_id, {}))["reason"] == "reauth_successful"
    await hass.async_block_till_done()
    assert entry.state.value == "loaded"
    assert entry.data["security"] == "password"
    assert entry.data["installation_id"] == "aabbccddeeff"
    assert len(received) == 1
    assert await hass.config_entries.async_unload(entry.entry_id)


async def gx_review(hass, gx):
    manager = hass.config_entries.flow
    info = discovery(gx, X_MqttTokenPairing="0", X_MqttOnLan="1")
    form = await manager.async_init(DOMAIN, context={"source": "ssdp"}, data=info)
    flow_id = form["flow_id"]
    await manager.async_configure(flow_id, {"port": gx.port})
    await manager.async_configure(flow_id, {})
    return await manager.async_configure(
        flow_id, {"username": gx.username, "password": gx.password}
    )


async def test_review_pins_unique_instances_and_explains_optional_capabilities(flow_hass, gx):
    hass, _ = flow_hass
    form = await gx_review(hass, gx)
    assert set(form["data_schema"].schema) == {"meter", "grid_source", "phase_count"}
    summary = form["description_placeholders"]["capabilities"]
    assert "Battery SOC 65 %" in summary
    assert "Permanent AC power 50 W" in summary
    assert "RAM AC grid inactive" in summary
    assert "Maximum feed-in -1 W" in summary
    assert "Discharge hold inactive" in summary
    assert "DC PV feed-in 0" in summary
    assert "Configured recovery minimum missing" in summary
    assert "Active limit (diagnostic) missing" in summary
    assert "Grid import missing" in summary
    assert "Grid export missing" in summary
    result = await finish_review(hass, form["flow_id"])
    entry = result["result"]
    try:
        assert entry.data["binding"] == {
            "settings": "0", "hub4": "0", "meter": "30",
            "phase_count": "3", "grid_source": "phases", "recovery": False,
        }
        status = entry.runtime_data.status
        assert not status.blockers
        assert status.readings["battery_power"].value == 0
        assert status.readings["ram"].state == "inactive"
        assert status.readings["minimum_soc"].state == "missing"
        assert not any(path.startswith("W/") for _, path in traffic(gx))
    finally:
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_review_rechecks_blockers_before_saving(flow_hass, gx):
    hass, _ = flow_hass
    form = await gx_review(hass, gx)
    await gx.control(lost_soc=True)
    retry = await hass.config_entries.flow.async_configure(form["flow_id"], {})
    assert retry["errors"] == {"base": "gx_missing"}
    assert "Battery SOC missing" in retry["description_placeholders"]["blockers"]
    assert not hass.config_entries.async_entries(DOMAIN)
    assert not any(path.startswith("W/") for _, path in traffic(gx))


@pytest.mark.parametrize("gx", [{"omit": [
    "grid/30/Ac/Power", "hub4/0/Overrides/Setpoint", "hub4/0/Overrides/MaxDischargePower",
]}], indirect=True)
async def test_missing_services_do_not_offer_none_as_only_choice(flow_hass, gx):
    hass, _ = flow_hass
    form = await gx_review(hass, gx)
    fields = form["data_schema"].schema
    assert set(fields) == {"grid_source", "phase_count"}
    assert "meter" not in fields["grid_source"].config["options"]
    assert "RAM AC grid missing" in form["description_placeholders"]["blockers"]
    retry = await hass.config_entries.flow.async_configure(form["flow_id"], {})
    assert retry["errors"] == {"base": "gx_missing"}
    assert not hass.config_entries.async_entries(DOMAIN)
    assert not any(path.startswith("W/") for _, path in traffic(gx))


async def test_review_rechecks_automatic_targets_and_recovery(flow_hass):
    hass, _ = flow_hass
    if not which("mosquitto") or not which("mosquitto_passwd"):
        pytest.skip("GX simulator requires Mosquitto")
    reports = [("settings/0/Settings/CGwacs/BatteryLife/MinimumSocLimit", 15)]
    async with simulator(sync_reports=reports) as gx:
        form = await gx_review(hass, gx)
        assert "recovery" in form["data_schema"].schema
        assert "hub4" not in form["data_schema"].schema
        manager = hass.config_entries.flow
        reports.clear()
        retry = await manager.async_configure(form["flow_id"], {"recovery": True})
        assert retry["errors"] == {"recovery": "gx_minimum_missing"}
        assert retry["data_schema"]({})["recovery"] is True
        reports.append(("hub4/3/Overrides/Setpoint", None))
        retry = await manager.async_configure(form["flow_id"], {"recovery": False})
        assert retry["errors"] == {"base": "gx_changed"}
        assert "hub4" in retry["data_schema"].schema
        with pytest.raises(InvalidData):
            await manager.async_configure(form["flow_id"], {})
        assert not any(path.startswith("W/") for _, path in traffic(gx))


@pytest.mark.parametrize("gx", [{
    "reports": {
        "settings/7/Settings/CGwacs/BatteryLife/MinimumSocLimit": 15,
        "system/0/Control/ActiveSocLimit": 30,
        "settings/7/Settings/CGwacs/AcPowerSetPoint": -40,
        "settings/7/Settings/CGwacs/MaxFeedInPower": 0,
        "hub4/3/Overrides/Setpoint": None,
        "grid/7/Ac/Power": -125,
        "grid/7/Ac/Energy/Forward": 0,
        "grid/7/Ac/L1/Energy/Reverse": 111,
        "grid/30/Ac/Energy/Reverse": 222,
    }
}], indirect=True)
async def test_multiple_candidates_require_independent_selection(flow_hass, gx):
    hass, _ = flow_hass
    form = await gx_review(hass, gx)
    summary = form["description_placeholders"]["capabilities"]
    assert "grid 30" in summary and "grid 7" in summary
    manager = hass.config_entries.flow
    choices = {"settings": "7", "hub4": "3", "meter": "7", "grid_source": "meter", "recovery": True}
    for key in ("settings", "hub4", "meter"):
        field = next(field for field in form["data_schema"].schema if field == key)
        assert field.description == {"suggested_value": ""}
        with pytest.raises(InvalidData):
            await manager.async_configure(form["flow_id"], {k: v for k, v in choices.items() if k != key})
    entry = (await finish_review(hass, form["flow_id"], choices))["result"]
    try:
        readings = entry.runtime_data.status.readings
        assert readings["permanent"].value == -40
        assert readings["feed_in"].value == 0
        assert readings["hold"].state == "missing"
        assert readings["minimum_soc"].value == 15
        assert readings["active_limit"].value == 30
        assert readings["import"].value == 0
        assert readings["export"].state == "missing"
        assert readings["meter_power"].value == -125
    finally:
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_reauth_and_reload_cannot_change_lost_meter_or_topology(flow_hass, gx):
    hass, _ = flow_hass
    hass.states.async_set("sensor.grid_power", "888", {"unit_of_measurement": "W"})
    binding = {"phase_count": "1", "grid_source": "meter", "meter": "7",
               "settings": "7", "hub4": "0", "recovery": False}
    entry = gx_entry(gx, binding=binding, password="revoked")
    await hass.config_entries.async_add(entry)
    await hass.async_block_till_done()
    manager = hass.config_entries.flow
    (progress,) = manager.async_progress_by_handler(DOMAIN)
    flow_id = progress["flow_id"]
    await manager.async_configure(flow_id, {})
    review = await manager.async_configure(
        flow_id, {"username": gx.username, "password": gx.password}
    )
    assert review["data_schema"]({}) == {}
    preview = review["description_placeholders"]
    assert "Selected grid power · meter 7 · missing" in preview["capabilities"]
    assert "grid 7 (selected)** · Grid total missing, Grid import missing, Grid export missing" in preview["capabilities"]
    assert "grid 30** · Grid total 300 W" in preview["capabilities"]
    assert "Settings 7 (selected) · Unknown Hub4 mode" in preview["guards"]
    assert "Settings 0" in preview["guards"]
    await manager.async_configure(flow_id, {})
    await hass.async_block_till_done()
    try:
        assert entry.data["binding"] == binding
        assert entry.runtime_data.status.grid_power.value is None
        await gx.control(mqtt_outage=True)
        await eventually(lambda: entry.runtime_data.status is None)
        await gx.control(mqtt_outage=False)
        await eventually(lambda: entry.runtime_data.status is not None)
        assert entry.runtime_data.status.grid_power.value is None
        await hass.config_entries.async_reload(entry.entry_id)
        assert entry.runtime_data.status.grid_power.value is None
        form = await manager.async_init(
            DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id}
        )
        flow_id = form["flow_id"]
        form = await manager.async_configure(flow_id, {})
        assert form["data_schema"]({}) == {
            "settings": "7", "meter": "7", "grid_source": "meter", "phase_count": "1",
        }
        assert "Selected grid power · meter 7 · missing" in form["description_placeholders"]["capabilities"]
        result = await finish_review(hass, flow_id, {"settings": "0", "meter": "30", "phase_count": "3"})
        assert result["reason"] == "reconfigure_successful"
        await hass.async_block_till_done()
        assert entry.runtime_data.status.grid_power.value == 300
        # A hidden phase count cannot change the confirmed topology.
        assert entry.data["binding"] == {**binding, "settings": "0", "meter": "30"}
    finally:
        assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("gx", [{
    "reports": {
        "settings/0/Settings/CGwacs/Hub4Mode": 2,
        "settings/0/Settings/CGwacs/BatteryLife/State": 11,
        "settings/0/Settings/DynamicEss/Mode": 1,
        "settings/0/Settings/CGwacs/BatteryLife/Schedule/Charge/4/Day": 0,
        "system/0/Control/ScheduledCharge": 0,
        "system/0/Ac/Grid/NumberOfPhases": 1,
        "system/0/Ac/Grid/L1/Power": -39,
        "grid/30/Ac/Energy/Reverse": -1,
        "settings/0/Settings/CGwacs/OvervoltageFeedIn": 2,
        "settings/0/Settings/CGwacs/MaxDischargePower": 500,
    },
    "omit": ["hub4/0/Overrides/MaxDischargePower", "system/0/Dc/Battery/Power"],
}], indirect=True)
async def test_conflicts_and_missing_optional_features_allow_monitoring(flow_hass, gx):
    hass, _ = flow_hass
    form = await gx_review(hass, gx)
    preview = form["description_placeholders"]
    assert "Optimized without BatteryLife" in preview["guards"]
    assert "Dynamic ESS enabled" in preview["guards"]
    assert "Charge slot 4 enabled" in preview["guards"]
    assert "Charge slot 0 unknown" in preview["guards"]
    assert "DC PV feed-in invalid" in preview["capabilities"]
    assert "Battery power missing" in preview["capabilities"]
    assert "Discharge hold missing" in preview["capabilities"]
    assert "Grid export invalid" in preview["capabilities"]
    assert preview["blockers"] == "None"
    assert "recovery" not in form["data_schema"].schema
    entry = (await finish_review(hass, form["flow_id"]))["result"]
    try:
        assert entry.runtime_data.status.grid_power.value == -39
        assert not entry.runtime_data.status.guards.clear
        assert not any(path.startswith("W/") for _, path in traffic(gx))
    finally:
        assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("gx", [{
    "omit": ["system/0/Dc/Battery/Soc", "hub4/0/Overrides/Setpoint",
             "settings/0/Settings/CGwacs/AcPowerSetPoint", "settings/0/Settings/CGwacs/MaxFeedInPower",
             "system/0/Ac/Grid/L2/Power"],
}], indirect=True)
async def test_missing_targets_and_partial_phase_total_are_visible(flow_hass, gx):
    hass, _ = flow_hass
    form = await gx_review(hass, gx)
    preview = form["description_placeholders"]
    for role in ("Battery SOC", "RAM AC grid", "Permanent AC power", "Maximum feed-in"):
        assert f"{role} missing" in preview["blockers"]
    assert "Phase total unavailable" in preview["capabilities"]
    retry = await hass.config_entries.flow.async_configure(form["flow_id"], {})
    assert retry["errors"] == {"base": "gx_missing"}
    assert not hass.config_entries.async_entries(DOMAIN)
    assert not any(path.startswith("W/") for _, path in traffic(gx))


@pytest.mark.parametrize("gx", [{
    "reports": {"grid/7/Ac/Power": -125}, "omit": ["grid/30/Ac/Power"],
}], indirect=True)
async def test_new_candidate_before_submit_requires_review(flow_hass, gx):
    hass, _ = flow_hass
    form = await gx_review(hass, gx)
    assert form["data_schema"]({})["meter"] == "7"
    await gx.control(grid=300)
    retry = await hass.config_entries.flow.async_configure(form["flow_id"], {})
    assert retry["errors"] == {"base": "gx_changed"}
    assert "Choose a meter instance" in retry["description_placeholders"]["blockers"]
    assert not hass.config_entries.async_entries(DOMAIN)


@pytest.mark.parametrize("gx", [{
    "reports": {"grid/7/Ac/Power": -125}, "omit": ["grid/30/Ac/Power"],
}], indirect=True)
@pytest.mark.parametrize("saved_meter", ["none", "30"])
async def test_reconfigure_keeps_explicit_meter_when_another_appears_at_save(controller_hass, gx, saved_meter):
    hass = controller_hass
    hass.states.async_set("sensor.epex_spot", "5", {"unit_of_measurement": "ct/kWh"})
    binding = {
        "settings": "0", "hub4": "0", "meter": saved_meter,
        "grid_source": "phases", "phase_count": "3", "recovery": False,
    }
    entry = gx_entry(gx, binding=binding, epex_spot_entity="sensor.epex_spot")
    await hass.config_entries.async_add(entry)
    manager = hass.config_entries.flow
    form = await manager.async_init(DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id})
    flow_id = form["flow_id"]
    review = await manager.async_configure(flow_id, {})
    assert review["data_schema"]({})["meter"] == saved_meter
    choices = {"meter": "7", "grid_source": "meter"}
    await manager.async_configure(flow_id, choices)
    await manager.async_configure(flow_id, {"epex_spot_entity": "sensor.epex_spot"})
    confirm = await manager.async_configure(flow_id, {})
    assert "meter 7 · -125 W" in confirm["description_placeholders"]["grid"]

    await gx.control(grid=300)
    retry = await manager.async_configure(flow_id, {})
    assert retry["step_id"] == "review" and retry["errors"] == {"base": "gx_changed"}
    assert retry["data_schema"]({}) == {**choices, "phase_count": "3"}
    assert entry.data["binding"] == binding
    assert (await finish_review(hass, flow_id))["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert entry.data["binding"] == {**binding, **choices}
    assert not any(path.startswith("W/") for _, path in traffic(gx))


@pytest.mark.skipif(not which("mosquitto") or not which("mosquitto_passwd"), reason="GX simulator requires Mosquitto")
async def test_explicit_meter_survives_two_candidate_changes(controller_hass):
    hass = controller_hass
    hass.states.async_set("sensor.epex_spot", "5", {"unit_of_measurement": "ct/kWh"})
    manager = hass.config_entries.flow
    reports = [("grid/30/Ac/Power", 300)]
    async with simulator(
        reports={"grid/7/Ac/Power": -125}, omit=["grid/30/Ac/Power"], sync_reports=reports,
    ) as gx:
        review = await gx_review(hass, gx)
        flow_id = review["flow_id"]
        assert "Choose a meter instance" in review["description_placeholders"]["blockers"]
        reports.clear()
        retry = await manager.async_configure(flow_id, {"meter": "7", "grid_source": "meter"})
        assert retry["errors"] == {"base": "gx_changed"}
        assert retry["data_schema"]({})["meter"] == "7"
        await manager.async_configure(flow_id, {})
        await manager.async_configure(flow_id, {"epex_spot_entity": "sensor.epex_spot"})
        confirm = await manager.async_configure(flow_id, {})
        assert "meter 7 · -125 W" in confirm["description_placeholders"]["grid"]
        await gx.control(grid=300)
        retry = await manager.async_configure(flow_id, {})
        assert retry["errors"] == {"base": "gx_changed"}
        assert retry["data_schema"]({})["meter"] == "7"
        assert not hass.config_entries.async_entries(DOMAIN)
        assert not any(path.startswith("W/") for _, path in traffic(gx))


@pytest.mark.parametrize("gx", [{
    "reports": {
        "grid/7/Ac/Power": -125,
        "settings/0/Settings/CGwacs/BatteryLife/MinimumSocLimit": 15,
    },
    "omit": ["grid/30/Ac/Power"],
}], indirect=True)
@pytest.mark.parametrize("at_save", [False, True])
async def test_late_candidate_keeps_explicit_choices_and_draft_settings(controller_hass, gx, at_save):
    hass = controller_hass
    hass.states.async_set("sensor.epex_spot", "5", {"unit_of_measurement": "ct/kWh"})
    manager = hass.config_entries.flow
    flow_id = (await gx_review(hass, gx))["flow_id"]
    choices = {"meter": "none", "grid_source": "none", "recovery": True}
    prices = {"epex_spot_entity": "sensor.epex_spot", "import_price_formula": "17"}
    inputs = {"power_limit": 1234, "soc_recovery_offset": 4, "soc_recovery_target_offset": 0}
    await manager.async_configure(flow_id, choices)
    await manager.async_configure(flow_id, prices)
    if at_save:
        assert (await manager.async_configure(flow_id, inputs))["step_id"] == "confirm"
    await gx.control(grid=300)  # A second meter becomes available.
    retry = await manager.async_configure(flow_id, {} if at_save else inputs)
    assert retry["step_id"] == "review"
    assert retry["errors"] == {"base": "gx_changed"}
    assert retry["data_schema"]({}) == {**choices, "phase_count": "3"}
    assert not hass.config_entries.async_entries(DOMAIN)

    rates = await manager.async_configure(flow_id, {})
    for field in rates["data_schema"].schema:
        if field in prices:
            assert field.description["suggested_value"] == prices[field]
    ranges = await manager.async_configure(flow_id, prices)
    assert inputs.items() <= ranges["data_schema"]({}).items()
    assert (await manager.async_configure(flow_id, {}))["step_id"] == "confirm"
    entry = (await manager.async_configure(flow_id, {}))["result"]
    assert choices.items() <= entry.data["binding"].items()
    assert entry.options["power_limit"] == 1234
    assert not any(path.startswith("W/") for _, path in traffic(gx))


@pytest.mark.parametrize("gx", [{"reports": {
    "settings/0/Settings/CGwacs/Hub4Mode": 1,
    "settings/0/Settings/CGwacs/BatteryLife/State": 8,
    **{f"settings/0/Settings/CGwacs/BatteryLife/Schedule/Charge/{i}/Day": -1 for i in range(5)},
}}], indirect=True)
async def test_runtime_guard_discovered_after_setup_stays_required_across_reload(flow_hass, gx):
    hass, _ = flow_hass
    entry = gx_entry(gx, binding={"settings": "0", "hub4": "0"})
    await hass.config_entries.async_add(entry)
    first = entry.runtime_data
    path = "system/0/DynamicEss/ChargeControlAcquired"
    try:
        assert first.status.guards.clear
        async with connection(gx, "late-guard") as publisher:
            publisher.publish(f"N/aabbccddeeff/{path}", '{"value":0}')
            await eventually(lambda: first.status.readings["acquired"].value == 0)
        assert first.status.guards.clear
        await hass.config_entries.async_reload(entry.entry_id)
        assert entry.runtime_data is not first
        status = entry.runtime_data.status
        assert not status.guards.clear
        assert status.readings["acquired"].state == "unavailable"
        assert status.readings["scheduled"].state == "missing"
        assert entry.data["runtime_guards"] == [path]
        assert not any(topic.startswith("W/") for _, topic in traffic(gx))
    finally:
        assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize(("source", "field", "error", "correction"), [
    ("meter", "meter", "gx_meter_missing", "30"),
    ("phases", "phase_count", "gx_phase_missing", "3"),
])
async def test_review_redisplays_incomplete_grid_selection_until_corrected(
    flow_hass, gx, source, field, error, correction
):
    hass, _ = flow_hass
    form = await gx_review(hass, gx)
    manager = hass.config_entries.flow
    choices = form["data_schema"]({"grid_source": source, field: "none"})
    retry = await manager.async_configure(form["flow_id"], choices)
    assert retry["errors"] == {field: error}
    assert not hass.config_entries.async_entries(DOMAIN)
    assert retry["data_schema"]({}) == choices
    entry = (await finish_review(hass, form["flow_id"], {field: correction}))["result"]
    try:
        assert entry.data["binding"] == {
            **choices, field: correction, "settings": "0", "hub4": "0", "recovery": False,
        }
        assert entry.runtime_data.status.grid_power.value == 300
        assert not any(path.startswith("W/") for _, path in traffic(gx))
    finally:
        assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("gx", [{"reports": {
    "settings/0/Settings/CGwacs/BatteryLife/MinimumSocLimit": 15,
}}], indirect=True)
async def test_prices_and_external_inputs_require_valid_units_and_directions(controller_hass, gx):
    hass = controller_hass
    manager = hass.config_entries.flow
    review = await gx_review(hass, gx)
    flow_id = review["flow_id"]
    prices = await manager.async_configure(flow_id, {"grid_source": "external", "recovery": True})
    assert prices["step_id"] == "prices"
    for entity, unit in (("buy", "ct/kWh"), ("sell", "EUR/kWh"), ("site", "kW"),
                         ("solar", "W"), ("load", "W"), ("energy", "kWh")):
        hass.states.async_set(f"sensor.{entity}", "5", {"unit_of_measurement": unit})

    hass.states.async_set("sensor.unrelated", "dry")
    bad = await manager.async_configure(flow_id, {"epex_spot_entity": "sensor.unrelated"})
    assert bad["errors"] == {"epex_spot_entity": "price_required"}

    rates = {"epex_spot_entity": "sensor.buy", "epex_export_entity": "sensor.sell",
             "import_price_formula": " price * 1.21 ", "export_price_formula": "8"}
    bad = await manager.async_configure(flow_id, {
        **rates, "epex_spot_entity": "sensor.site", "export_price_formula": "price / 0",
    })
    assert bad["errors"] == {
        "epex_spot_entity": "price_required", "export_price_formula": "invalid_price_formula",
    }
    inputs = await manager.async_configure(flow_id, rates)
    assert inputs["step_id"] == "inputs"
    with pytest.raises(InvalidData):
        await manager.async_configure(flow_id, {})
    meters = {"grid_power_entity": "sensor.site", "grid_consumption_entity": "sensor.energy",
              "solar_surplus_entity": "sensor.solar", "grid_consumer_entity": "sensor.load"}
    bad = await manager.async_configure(flow_id, {
        **meters, "grid_power_entity": "sensor.buy", "solar_surplus_entity": "sensor.site",
        "grid_feed_in_energy_entity": "sensor.energy", "soc_recovery_offset": 1.5,
    })
    assert bad["errors"] == {
        "grid_power_entity": "power_required", "solar_surplus_entity": "watts_required",
        "grid_feed_in_energy_entity": "distinct_meters",
        "soc_recovery_offset": "invalid_soc_recovery_offset",
    }
    confirm = await manager.async_configure(flow_id, {
        **meters, "use_solcast_forecast": False, "power_limit": 23000, "soc_recovery_offset": 1,
    })
    assert confirm["step_id"] == "confirm"
    summary = confirm["description_placeholders"]
    assert "External grid power · sensor.site" in summary["inputs"]
    assert "Import · sensor.buy · price * 1.21" in summary["prices"]
    assert "Export · sensor.sell · 8" in summary["prices"]
    assert "external HA sensor" in summary["grid"]
    result = await manager.async_configure(flow_id, {})
    entry = result["result"]
    assert entry.data["binding"]["grid_source"] == "external"
    assert entry.data["import_price_formula"] == "price * 1.21"
    assert entry.data["export_price_formula"] == "8"
    assert all(entry.data[key] == value for key, value in meters.items())
    assert entry.options["use_solcast_forecast"] is False
    assert entry.options["power_limit"] == 23000
    assert not any(path.startswith("W/") for _, path in traffic(gx))


async def test_options_preserve_concurrent_tariffs_and_validate_limits(flow_hass, gx):
    hass, _ = flow_hass
    entry = gx_entry(
        gx, binding={"settings": "0", "hub4": "0", "recovery": True}, epex_spot_entity="sensor.epex_spot",
        import_price_formula=" 25 ", export_price_formula="8",
    )
    await hass.config_entries.async_add(entry)
    manager = hass.config_entries.options
    try:
        menu = await manager.async_init(entry.entry_id)
        flow_id = menu["flow_id"]
        form = await manager.async_configure(flow_id, {"next_step_id": "prices"})
        assert form["step_id"] == "prices"
        rates = {"epex_spot_entity": "sensor.epex_spot", "import_price_formula": "25"}
        hass.config_entries.async_update_entry(entry, data={
            **entry.data, "import_price_formula": "45", "export_price_formula": "7",
        })
        retry = await manager.async_configure(flow_id, rates)
        assert retry["errors"] == {"export_price_formula": "tariff_changed"}
        form = await manager.async_configure(flow_id, rates)
        assert form["step_id"] == "inputs"
        limits = {"power_limit": 18000, "idle_setpoint_limit": 600}
        hass.config_entries.async_update_entry(entry, options=limits)
        for key in limits:
            for value in (float("nan"), float("inf")):
                retry = await manager.async_configure(flow_id, {**limits, key: value})
                assert retry["errors"] == {key: f"invalid_{key}"}
                assert entry.options == limits
        for key in ("power_limit", "idle_setpoint_limit", "soc_recovery_target_offset"):
            for value in (False, True, -1):
                with pytest.raises(InvalidData):
                    await manager.async_configure(flow_id, {key: value})
            retry = await manager.async_configure(flow_id, {
                "power_limit": 15000, "idle_setpoint_limit": 500, key: 1.5,
            })
            assert retry["errors"] == {key: f"invalid_{key}"}
        with pytest.raises(InvalidData):
            await manager.async_configure(flow_id, {"power_limit": 0})
        result = await manager.async_configure(flow_id, {
            "power_limit": 17000, "idle_setpoint_limit": 0, "soc_recovery_target_offset": 0,
        })
        assert result["type"] == "create_entry"
        await hass.async_block_till_done()
        assert entry.data["import_price_formula"] == "45"
        assert "export_price_formula" not in entry.data
        assert entry.data["replan_after_tariff_change"]
        assert entry.data["soc_recovery_target_offset"] == 0
        assert entry.options["power_limit"] == 17000
        assert entry.options["idle_setpoint_limit"] == 0
        assert entry.data["password"] == gx.password
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("gx", [{"reports": {
    "settings/0/Settings/CGwacs/BatteryLife/MinimumSocLimit": 15,
    "platform/0/ProductName": "GX simulator",
}}], indirect=True)
async def test_legacy_reconfigure_requires_meter_review_and_keeps_recovery(controller_hass, gx):
    hass = controller_hass
    manager = hass.config_entries.flow
    for entity, unit in (("buy", "ct/kWh"), ("site", "kW"), ("energy", "kWh")):
        hass.states.async_set(f"sensor.{entity}", "5", {"unit_of_measurement": unit})
    prices = {"epex_spot_entity": "sensor.buy", "import_price_formula": "25"}
    meters = {"grid_power_entity": "sensor.site", "grid_consumption_entity": "sensor.energy"}
    data = {
        **prices, **meters, "gx_minimum_soc_entity": "number.minimum",
        "soc_recovery_offset": 4, "soc_recovery_target_offset": 0,
    }
    entry = ConfigEntry(
        domain=DOMAIN, title="Saved controller", data=data, options={"power_limit": 24000},
        version=1, minor_version=2, source="user", unique_id=DOMAIN,
        discovery_keys=MappingProxyType({}), subentries_data=None,
    )
    await hass.config_entries.async_add(entry)
    for _ in range(2):
        form = await manager.async_init(
            DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id}
        )
        assert form["step_id"] == "connect"
        flow_id = form["flow_id"]
        review = await connect_gx(hass, gx, flow_id)
        assert review["description_placeholders"]["model"] == "GX simulator"
        source = next(field for field in review["data_schema"].schema if field == "grid_source")
        assert source.description == {"suggested_value": ""}
        with pytest.raises(InvalidData):
            await manager.async_configure(flow_id, {})
        assert review["data_schema"]({"grid_source": "external"})["recovery"] is True
        rates = await manager.async_configure(flow_id, {"grid_source": "external"})
        for key in rates["data_schema"].schema:
            if key in prices:
                assert key.description["suggested_value"] == prices[key]
        inputs = await manager.async_configure(flow_id, prices)
        for key in inputs["data_schema"].schema:
            if key in meters:
                assert key.description["suggested_value"] == meters[key]
        retry = await manager.async_configure(flow_id, meters)
        assert retry["errors"] == {"confirm_meters": "review_meters"}
        confirm = await manager.async_configure(flow_id, {**meters, "confirm_meters": True})
        assert confirm["step_id"] == "confirm"
        assert "24000" in str(confirm["description_placeholders"])
        manager.async_abort(flow_id)
        assert entry.data["gx_minimum_soc_entity"] == "number.minimum"
        assert "installation_id" not in entry.data
        assert not any(path.startswith("W/") for _, path in traffic(gx))
        await hass.config_entries.async_reload(entry.entry_id)


async def test_replacement_rechecks_identity_and_requires_review_of_old_obligations(controller_hass, gx):
    hass = controller_hass
    manager = hass.config_entries.flow
    hass.states.async_set("sensor.epex_spot", "5", {"unit_of_measurement": "ct/kWh"})
    old = "112233445566"
    entry = gx_entry(
        gx, installation_id=old, binding={"settings": "7", "hub4": "3", "meter": "4"},
        epex_spot_entity="sensor.epex_spot", import_price_formula="35",
        runtime_guards=["system/0/Control/ScheduledCharge"],
    )
    store = Store(hass, 1, f"{DOMAIN}.gx_control.{entry.entry_id}")
    record = {
        "target": {"installation_id": old, "settings": "7", "hub4": "3"},
        "state": {
            "hold": True, "permanent": False, "reason": "Connection lost",
            "previous_mode": "manual", "conflict": False, "ram": 400, "recheck_ram": False,
            "feed_unverified": False, "confirmed_limit": None,
        },
    }
    await store.async_save(record)
    await hass.config_entries.async_add(entry)
    hass.config_entries.async_update_entry(entry, options={"power_limit": 24000})
    form = await manager.async_init(
        DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    flow_id = form["flow_id"]
    retry = await manager.async_configure(flow_id, {"replace_gx": True})
    assert retry["errors"] == {"security": "new_credentials"}
    review = await connect_gx(hass, gx, flow_id, replace_gx=True)
    assert review["data_schema"]({})["meter"] == "30"
    await manager.async_configure(flow_id, {})
    await manager.async_configure(flow_id, {
        "epex_spot_entity": "sensor.epex_spot", "import_price_formula": "35",
    })
    confirm = await manager.async_configure(flow_id, {})
    for identity in (old, "aabbccddeeff"):
        assert identity in str(confirm["description_placeholders"])
    retry = await manager.async_configure(flow_id, {})
    assert retry["errors"] == {"base": "replacement_blocked"}
    assert entry.data["installation_id"] == old
    saved = await manager.async_configure(flow_id, {"resolved": True})
    assert saved["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert entry.data["installation_id"] == "aabbccddeeff"
    assert entry.data["import_price_formula"] == "35"
    assert not entry.data["runtime_guards"]
    assert entry.options["power_limit"] == 24000
    assert entry.runtime_data.control.mode == "off"
    assert not entry.runtime_data.control.cleanup
    assert (await store.async_load())["target"]["installation_id"] == old
    assert not any(path.startswith("W/") for _, path in traffic(gx))


async def test_confirm_rechecks_required_inputs_and_gx_before_saving(flow_hass, gx):
    hass, _ = flow_hass
    manager = hass.config_entries.flow
    review = await gx_review(hass, gx)
    flow_id = review["flow_id"]
    await manager.async_configure(flow_id, {})
    rates = {"epex_spot_entity": "sensor.epex_spot"}
    await manager.async_configure(flow_id, rates)
    await manager.async_configure(flow_id, {})
    hass.states.async_remove("sensor.epex_spot")
    retry = await manager.async_configure(flow_id, {})
    assert retry["step_id"] == "prices"
    assert retry["errors"] == {"epex_spot_entity": "entity_not_found"}
    hass.states.async_set("sensor.epex_spot", "5", {"unit_of_measurement": "ct/kWh"})
    await manager.async_configure(flow_id, rates)
    await manager.async_configure(flow_id, {})
    await gx.control(lost_soc=True)
    retry = await manager.async_configure(flow_id, {})
    assert retry["step_id"] == "review"
    assert retry["errors"] == {"base": "gx_missing"}
    assert not hass.config_entries.async_entries(DOMAIN)
    assert not any(path.startswith("W/") for _, path in traffic(gx))


async def test_options_do_not_overwrite_changes_during_meter_review(flow_hass, gx):
    hass, _ = flow_hass
    manager = hass.config_entries.options
    entry = gx_entry(gx, binding={"settings": "0", "hub4": "0"},
                     epex_spot_entity="sensor.epex_spot", import_price_formula="17")
    await hass.config_entries.async_add(entry)
    try:
        menu = await manager.async_init(entry.entry_id)
        flow_id = menu["flow_id"]
        await manager.async_configure(flow_id, {"next_step_id": "prices"})
        await manager.async_configure(flow_id, {
            "epex_spot_entity": "sensor.epex_spot", "import_price_formula": "18",
        })
        hass.config_entries.async_update_entry(entry, data={**entry.data, "import_price_formula": "20"})
        retry = await manager.async_configure(flow_id, {})
        assert retry["errors"] == {"import_price_formula": "tariff_changed"}
        assert entry.data["import_price_formula"] == "20"
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
