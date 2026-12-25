"""Read-only GX connection coverage through Home Assistant."""

import asyncio
from shutil import which
from types import MappingProxyType
from unittest.mock import patch

import pytest
from homeassistant.components import ssdp
from homeassistant.config_entries import ConfigEntry
from homeassistant.data_entry_flow import InvalidData
from homeassistant.helpers.service_info.ssdp import SsdpServiceInfo

from custom_components.victron_charge_control.const import DOMAIN
from dev.gx.lab import fingerprint, simulator
from dev.gx.tests.test_protocol import eventually, traffic

from .test_config_flow import flow_hass as flow_hass  # noqa: PLC0414


@pytest.fixture
async def gx():
    if not which("mosquitto") or not which("mosquitto_passwd"):
        pytest.skip("GX simulator requires Mosquitto")
    async with simulator() as lab:
        yield lab


async def test_manual_password_requires_mqtt_trust(flow_hass, gx):
    hass, _ = flow_hass
    manager = hass.config_entries.flow
    menu = await manager.async_init(DOMAIN, context={"source": "user"})
    flow_id = menu["flow_id"]
    await manager.async_configure(flow_id, {"next_step_id": "connect"})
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
    result = await manager.async_configure(flow_id, {})
    entry = result["result"]
    assert entry.unique_id == DOMAIN
    assert entry.data["installation_id"] == "aabbccddeeff"
    assert entry.data["mqtt_pin"] == fingerprint(gx.mqtt_tls)
    assert entry.data["password"] == gx.password
    assert not entry.supports_options
    duplicate = await manager.async_init(DOMAIN, context={"source": "user"})
    assert duplicate["reason"] == "single_instance_allowed"
    assert entry.state.value == "loaded"
    client = entry.runtime_data
    assert client.snapshot is not None
    assert not any(path.startswith("W/") for _, path in traffic(gx))
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert client.snapshot is None


def discovery(gx, **properties):
    return SsdpServiceInfo(
        ssdp_usn="uuid:gx",
        ssdp_st="upnp:rootdevice",
        ssdp_location=f"https://{gx.host}/device.xml",
        upnp={"manufacturer": "Victron Energy", "X_MqttTokenPairing": "1", **properties},
    )


async def test_ssdp_pairing_separately_confirms_https_and_mqtt(flow_hass, gx, caplog):
    hass, coordinator = flow_hass
    manager = hass.config_entries.flow
    form = await manager.async_init(DOMAIN, context={"source": "ssdp"}, data=discovery(gx))
    flow_id = form["flow_id"]
    assert form["step_id"] == "connect"
    assert form["data_schema"]({}) == {"host": "127.0.0.1", "security": "pair"}
    form = await manager.async_configure(flow_id, {"port": gx.port})
    assert form["step_id"] == "pairing"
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
    entry = (await manager.async_configure(flow_id, {}))["result"]
    assert entry.data["https_pin"] == fingerprint(gx.https_tls)
    assert entry.data["mqtt_pin"] == fingerprint(gx.mqtt_tls)
    assert entry.data["security"] == "pair"
    coordinator.assert_not_called()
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
    result = await manager.async_configure(flow_id, {})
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
        writer.write(b"\x20\x02\x00\x05")  # MQTT 3.1.1 CONNACK, not authorized
        await writer.drain()
        writer.close()

    async with await asyncio.start_server(reject, "127.0.0.1", 0) as server:
        yield server.sockets[0].getsockname()[1], received


async def test_plaintext_is_explicit_and_never_sends_credentials(flow_hass, rejected_plaintext_login):
    hass, _ = flow_hass
    port, received = rejected_plaintext_login
    manager = hass.config_entries.flow
    menu = await manager.async_init(DOMAIN, context={"source": "user"})
    flow_id = menu["flow_id"]
    await manager.async_configure(flow_id, {"next_step_id": "connect"})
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


async def test_failed_validation_releases_both_clients_without_writes(flow_hass, gx):
    hass, _ = flow_hass
    await gx.control(firmware="v3.49")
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
