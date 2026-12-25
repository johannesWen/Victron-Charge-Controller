"""Network boundary checks for the disposable GX lab."""

import asyncio
import socket
import xml.etree.ElementTree as ET

import aiohttp
import pytest
from victron_mqtt import (
    AuthenticationError,
    CannotConnectError,
    Hub,
    PairingError,
    request_pairing_token,
)

from dev.gx.lab import simulator


async def test_broker_rejects_bad_credentials():
    async with simulator() as lab:
        hub = Hub(
            "127.0.0.1", lab.port, lab.username, "wrong",
            use_ssl=True, ssl_context=lab.mqtt_tls,
        )
        with pytest.raises(AuthenticationError):
            await hub.connect()


async def test_pairing_issues_credentials_only_for_supported_role():
    async with simulator() as lab:
        connector = aiohttp.TCPConnector(ssl=lab.https_tls)
        async with aiohttp.ClientSession(connector=connector) as session:
            with pytest.raises(PairingError, match="HTTP 403"):
                await request_pairing_token(lab.host, "vcc", role="other", session=session)
            token = await request_pairing_token(lab.host, "vcc", session=session)
            assert token.token_name == lab.username
            assert token.password == lab.password
            assert lab.pairing_requests == 2


async def test_replaced_certificates_block_pairing_and_mqtt_before_authentication():
    async with simulator() as old:
        trusted_https = old.https_tls

    async with simulator() as lab:
        for wrong_trust in (trusted_https, lab.mqtt_tls):
            connector = aiohttp.TCPConnector(ssl=wrong_trust)
            async with aiohttp.ClientSession(connector=connector) as session:
                with pytest.raises(aiohttp.ClientConnectorCertificateError):
                    await request_pairing_token(lab.host, "vcc", session=session)
        assert lab.pairing_requests == 0

        await lab.rotate_mqtt_certificate()
        hub = Hub(
            "127.0.0.1", lab.port, lab.username, lab.password,
            use_ssl=True, ssl_context=lab.mqtt_tls,
        )
        with pytest.raises(CannotConnectError):
            await hub.connect()
        assert sum("New client connected" in line for line in lab.trace) == 1
        assert any("unknown ca" in line.lower() for line in lab.trace)


async def test_loopback_ssdp_discovery_advertises_gx_pairing():
    async with simulator() as lab:
        loop = asyncio.get_running_loop()
        search = (
            b'M-SEARCH * HTTP/1.1\r\nMAN: "ssdp:discover"\r\n'
            b'ST: ssdp:all\r\nMX: 1\r\n\r\n'
        )
        with socket.socket(type=socket.SOCK_DGRAM) as client:
            client.setblocking(False)
            await loop.sock_sendto(client, search, ("127.0.0.1", lab.ssdp_port))
            reply = await asyncio.wait_for(loop.sock_recv(client, 2048), 2)
        assert reply.startswith(b"HTTP/1.1 200 OK")
        location = f"https://{lab.host}/device.xml"
        assert f"LOCATION: {location}" in reply.decode()
        async with aiohttp.ClientSession() as session:
            async with session.get(location, ssl=lab.https_tls) as response:
                device = ET.fromstring(await response.read()).find("{*}device")
        assert device.findtext("{*}manufacturer") == "Victron Energy"
        assert device.findtext("{*}X_MqttOnLan") == "1"
        assert device.findtext("{*}X_MqttTokenPairing") == "1"
