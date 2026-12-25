"""Verify trust and credential handling against real TLS peers on loopback."""

import asyncio
import logging
import ssl

import paho.mqtt.client as mqtt
import pytest
from aiohttp import web

from custom_components.victron_charge_control.const import DOMAIN
from custom_components.victron_charge_control.victron import trust

from dev.gx.lab import LOCAL as HOST, fingerprint, generate_certificate

from .test_config_flow import flow_hass as flow_hass


def _rotate_certificate(context, tmp_path):
    trust_context = generate_certificate(tmp_path, "cert")
    context.load_cert_chain(tmp_path / "cert.pem", tmp_path / "cert.key")
    return fingerprint(trust_context)


@pytest.fixture
def peer(tmp_path):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    return context, _rotate_certificate(context, tmp_path)


@pytest.fixture
async def tls_endpoint(peer):
    context, pin = peer
    traffic = asyncio.Queue()

    async def record(reader, writer):
        try:
            traffic.put_nowait(await reader.read(1024))
        except ConnectionResetError:
            # Aborting a handshake can reset TCP instead of signaling EOF.
            traffic.put_nowait(b"")
        finally:
            writer.close()

    async with await asyncio.start_server(record, HOST, 0, ssl=context) as server:
        yield server.sockets[0].getsockname()[1], pin, traffic, server


async def test_mqtt_checks_peer_before_connect_packet_on_every_handshake(
    tls_endpoint, peer, tmp_path
):
    port, pin, traffic, _ = tls_endpoint
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.username_pw_set("private-user", "secret")
    client.tls_set_context(trust.mqtt_context(pin))
    await asyncio.to_thread(client.connect, HOST, port)
    assert b"secret" in await asyncio.wait_for(traffic.get(), 2)
    client.disconnect()

    # Rotate the certificate on the same host and port.
    _rotate_certificate(peer[0], tmp_path)
    with pytest.raises(trust.TrustError):
        await asyncio.to_thread(client.reconnect)
    assert await asyncio.wait_for(traffic.get(), 2) == b""


@pytest.mark.parametrize("ca_trusted", [True, False])
async def test_probe_identifies_the_actual_leaf_without_sending_data(
    tls_endpoint, ca_trusted, tmp_path, monkeypatch
):
    port, pin, traffic, _ = tls_endpoint
    if ca_trusted:
        monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "cert.pem"))

    assert await trust.probe(HOST, port) == (pin, ca_trusted)
    assert await asyncio.wait_for(traffic.get(), 2) == b""


@pytest.fixture
async def pairing_server(peer):
    context, pin = peer
    requests = []

    async def handler(request):
        fields = await request.post()
        requests.append(fields)
        if fields["device_id"] == "redirect":
            raise web.HTTPTemporaryRedirect(location="/auth/generate-token/")
        if fields["device_id"] == "denied":
            raise web.HTTPForbidden(text="raw secret error")
        if fields["device_id"] == "incomplete":
            return web.json_response({"token_name": None, "password": "secret"})
        if fields["device_id"] == "malformed":
            return web.Response(text="raw secret error")
        return web.json_response({"token_name": "private-user", "password": "secret"})

    app = web.Application()
    app.router.add_post("/auth/generate-token/", handler)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        site = web.TCPSite(runner, HOST, 0, ssl_context=context)
        await site.start()
        yield runner.addresses[0][1], pin, requests
    finally:
        await runner.cleanup()


async def test_pairing_checks_https_pin_before_post_and_keeps_token_private(
    pairing_server, caplog
):
    port, pin, requests = pairing_server
    caplog.set_level(logging.DEBUG)
    for wrong_pin in (None, "00" * 32):
        with pytest.raises(trust.TrustError):
            await trust.pair(HOST, "controller1", wrong_pin, port=port)
    assert requests == []

    assert await trust.pair(HOST, "controller1", pin, port=port) == (
        "private-user", "secret"
    )
    assert [r["device_id"] for r in requests] == ["controller1"]
    assert "private-user" not in caplog.text
    assert "secret" not in caplog.text


@pytest.mark.parametrize("device", ["denied", "incomplete", "malformed"])
async def test_pairing_errors_keep_response_out_of_logs_and_exceptions(
    pairing_server, caplog, device
):
    port, pin, _ = pairing_server
    caplog.set_level(logging.DEBUG)
    with pytest.raises(trust.AuthenticationError) as error:
        await trust.pair(HOST, device, pin, port=port)
    assert "secret" not in str(error.value)
    assert "secret" not in caplog.text


async def test_pairing_never_forwards_a_post_to_a_redirect_target(pairing_server):
    port, pin, requests = pairing_server
    with pytest.raises(trust.TrustError):
        await trust.pair(HOST, "redirect", pin, port=port)
    assert len(requests) == 1


async def test_probe_rejects_wrong_host_even_if_the_issuer_is_trusted(
    tls_endpoint, tmp_path, monkeypatch
):
    port, _, _, _ = tls_endpoint
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "cert.pem"))
    with pytest.raises(trust.TrustError):
        await trust.probe("localhost", port)


@pytest.mark.parametrize("reason", ["untrusted", "cannot_connect"])
async def test_pairing_interruption_after_probe_never_posts_token_request(
    flow_hass, peer, tls_endpoint, tmp_path, reason,
):
    hass, _ = flow_hass
    manager = hass.config_entries.flow
    form = await manager.async_init(DOMAIN, context={"source": "user"})
    flow_id = form["flow_id"]
    await manager.async_configure(flow_id, {"host": HOST, "security": "pair"})
    port, pin, traffic, server = tls_endpoint
    trust_form = await manager.async_configure(flow_id, {"https_port": port})
    assert trust_form["description_placeholders"]["fingerprint"] == pin
    assert await asyncio.wait_for(traffic.get(), 2) == b""
    if reason == "untrusted":
        _rotate_certificate(peer[0], tmp_path)
    else:
        server.close()
    result = await manager.async_configure(flow_id, {})
    assert result["reason"] == reason
    assert not hass.config_entries.async_entries(DOMAIN)
    if reason == "untrusted":
        assert await asyncio.wait_for(traffic.get(), 2) == b""
