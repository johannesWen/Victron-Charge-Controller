"""Read-only controller connection over real loopback MQTT sockets."""

import asyncio
import json
import logging
import secrets
import time

import pytest

from victron.client import GXClient, IdentityError, UnsupportedFirmware
from victron.trust import AuthenticationError, TrustError

from dev.gx.lab import fingerprint, simulator
from dev.gx.tests.test_protocol import SOC, connection, drop, eventually, traffic, writer_id


def settings(lab):
    return {
        "host": "127.0.0.1",
        "port": lab.port,
        "security": "password",
        "username": lab.username,
        "password": lab.password,
        "mqtt_pin": fingerprint(lab.mqtt_tls),
    }


async def test_read_only_connection_requires_full_refresh():
    async with simulator() as lab:
        client = GXClient(settings(lab))
        try:
            identity = await client.start()
            assert identity.installation_id == "aabbccddeeff"
            assert identity.firmware == "v3.85"
            assert client.snapshot[SOC] == 65
        finally:
            await client.stop()
        assert client.snapshot is None
        assert not any(path.startswith("W/") for _, path in traffic(lab))


@pytest.mark.parametrize(("firmware", "security", "supported"), [
    ("v3.49", "password", False),
    ("v3.50", "password", True),
    ("v3.79", "pair", False),
    ("v3.80", "pair", True),
    ("unknown", "password", False),
])
async def test_firmware_and_pairing_boundaries(firmware, security, supported):
    async with simulator() as lab:
        await lab.control(firmware=firmware)
        client = GXClient({**settings(lab), "security": security})
        try:
            if supported:
                assert (await client.start()).firmware == firmware
            else:
                with pytest.raises(UnsupportedFirmware):
                    await client.start()
                assert client.snapshot is None
        finally:
            await client.stop()


@pytest.mark.parametrize("ambiguous", [False, True])
async def test_reject_replacement_or_multiple_installations(ambiguous):
    async with simulator() as lab:
        data = settings(lab)
        other = "112233445566"
        if ambiguous:
            async with connection(lab, "other-gx") as gx:
                gx.publish(
                    f"N/{other}/system/0/Serial", json.dumps({"value": other}), retain=True
                )
        else:
            data["installation_id"] = other
        client = GXClient(data)
        try:
            with pytest.raises(IdentityError):
                await client.start()
            assert client.snapshot is None
        finally:
            await client.stop()


async def test_mqtt_logs_exclude_credentials(caplog):
    caplog.set_level(logging.DEBUG, logger="victron_mqtt")
    async with simulator() as lab:
        client = GXClient(settings(lab))
        try:
            await client.start()
        finally:
            await client.stop()
        assert lab.username not in caplog.text
        assert lab.password not in caplog.text


@pytest.mark.parametrize(("changes", "error"), [
    ({"mqtt_pin": "0" * 64}, TrustError),
    ({"security": "plaintext"}, AuthenticationError),
    ({"password": "revoked"}, AuthenticationError),
])
async def test_no_downgrade_or_credentials_over_plaintext(changes, error):
    async with simulator() as lab:
        client = GXClient({**settings(lab), **changes})
        try:
            async with asyncio.timeout(3):
                with pytest.raises(error):
                    await client.start()
            assert client.snapshot is None
            # The only successful login belongs to the emulator itself.
            assert sum("New client connected" in line for line in lab.trace) == 1
        finally:
            await client.stop()


def reader_id(lab):
    [reader] = {
        line.split()[3] for line in lab.trace
        if line.startswith("Received SUBSCRIBE from vcc-")
    }
    return reader


@pytest.mark.parametrize("channel", [writer_id, reader_id])
async def test_loss_of_either_channel_requires_a_new_snapshot(channel):
    async with simulator() as lab:
        client = GXClient(settings(lab))
        try:
            await client.start()
            assert client.snapshot[SOC] == 65
            await drop(lab, channel(lab))
            await eventually(lambda: client.snapshot is None)
            await lab.control(soc=78)
            await eventually(lambda: client.snapshot is not None)
            assert client.snapshot[SOC] == 78
        finally:
            await client.stop()
        assert client.snapshot is None
        assert not any(path.startswith("W/") for _, path in traffic(lab))


@pytest.mark.parametrize("rotate", [True, False])
async def test_auth_failure_during_reconnect_requires_reauth(rotate):
    async with simulator() as lab:
        reauth = asyncio.Event()
        client = GXClient(settings(lab), on_auth_failed=reauth.set)
        try:
            await client.start()
            if rotate:
                lab.mqtt_tls = await lab.rotate_mqtt_certificate()
            else:
                lab.password = secrets.token_urlsafe()
            await lab.control(mqtt_outage=True)
            await eventually(lambda: client.snapshot is None)
            await lab.control(mqtt_outage=False)
            await eventually(reauth.is_set)
            assert client.snapshot is None
            assert sum("New client connected" in line for line in lab.trace) == 4
        finally:
            await client.stop()


async def test_unload_closes_both_clients_and_cancels_reconnect():
    async with simulator() as lab:
        client = GXClient(settings(lab))
        await client.start()
        ids = reader_id(lab), writer_id(lab)
        await client.stop()
        for client_id in ids:
            await eventually(lambda: f"Client {client_id} disconnected." in lab.trace)

        # A second load stopped during reconnect must leave no active retry.
        await client.start()
        await lab.control(mqtt_outage=True)
        await eventually(lambda: client.snapshot is None)
        await client.stop()
        await lab.control(mqtt_outage=False, soc=81)
        await asyncio.sleep(1.5)
        assert client.snapshot is None
        assert sum("New client connected" in line for line in lab.trace) == 6
        assert not any(path.startswith("W/") for _, path in traffic(lab))


async def test_retained_sensor_is_not_fresh_data_on_reconnect():
    async with simulator() as lab:
        client = GXClient(settings(lab))
        try:
            await client.start()
            await lab.control(lost_soc=True)
            async with connection(lab, "stale") as publisher:
                publisher.publish(f"N/aabbccddeeff/{SOC}", '{"value": 44}', retain=True)
            await drop(lab, reader_id(lab))
            await eventually(lambda: client.snapshot is None)
            await eventually(lambda: client.snapshot is not None)
            assert SOC not in client.snapshot
            await lab.control(lost_soc=False, soc=0)
            await eventually(lambda: client.snapshot.get(SOC) == 0)
            await lab.control(sample="malformed")
            await eventually(lambda: SOC not in client.snapshot)
        finally:
            await client.stop()


async def test_explicit_anonymous_plaintext_is_read_only():
    async with simulator(anonymous=True) as lab:
        client = GXClient({
            "host": "127.0.0.1",
            "port": lab.anonymous_port,
            "security": "plaintext",
        })
        try:
            assert (await client.start()).installation_id == "aabbccddeeff"
            assert client.snapshot[SOC] == 65
        finally:
            await client.stop()
        assert not any(path.startswith("W/") for _, path in traffic(lab))


async def test_cancelling_setup_waits_for_inflight_tls_before_unloading():
    handshake = asyncio.Event()
    release = asyncio.Event()

    async def stalled_broker(reader, writer):
        await reader.read(1024)
        handshake.set()
        await release.wait()
        writer.close()
        await writer.wait_closed()

    async with await asyncio.start_server(stalled_broker, "127.0.0.1", 0) as broker:
        client = GXClient({
            "host": "127.0.0.1",
            "port": broker.sockets[0].getsockname()[1],
            "security": "password",
            "username": "anonymous",
            "password": "test",
        })
        starting = asyncio.create_task(client.start())
        await asyncio.wait_for(handshake.wait(), 3)
        starting.cancel()
        try:
            done, _ = await asyncio.wait({starting}, timeout=0.1)
            assert not done
        finally:
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await starting


async def test_hub_reconnect_during_busy_loop_discards_old_reports():
    async with simulator() as lab:
        client = GXClient(settings(lab))
        transient = "grid/30/Ac/L1/Power"
        try:
            await client.start()
            async with connection(lab, "transient-meter") as meter:
                meter.publish(f"N/aabbccddeeff/{transient}", '{"value": 500}')
                await eventually(lambda: client.snapshot.get(transient) == 500)
            await drop(lab, writer_id(lab))
            # Paho's network thread can reconnect while HA cannot poll the Hub.
            time.sleep(2)
            assert client.snapshot is None
            await eventually(lambda: client.snapshot is not None)
            assert transient not in client.snapshot
            assert client.snapshot[SOC] == 65
        finally:
            await client.stop()
