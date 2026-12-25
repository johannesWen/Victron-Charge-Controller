"""Public client and wire evidence for #215. Only run against the disposable GX."""

import asyncio
import json
import ssl
from collections import defaultdict
from contextlib import asynccontextmanager
from dataclasses import replace

import aiohttp
import paho.mqtt.client as mqtt
import pytest
from victron_mqtt import (
    GenericOnOff,
    Hub,
    NotConnectedError,
    WritableMetric,
    request_pairing_token,
)

from dev.gx.lab import simulator

SOC = "system/0/Dc/Battery/Soc"
READER = "vcc-reader"
RAM = "hub4/0/Overrides/Setpoint"
CGWACS = "settings/0/Settings/CGwacs"
WRITES = [
    ("system_ac_power_set_point", 80, f"{CGWACS}/AcPowerSetPoint", 80),
    ("hub4_ac_grid_setpoint", -500, RAM, -500),
    ("system_ess_max_feed_in_power", 0, f"{CGWACS}/MaxFeedInPower", 0),
    ("hub4_max_discharge_power", 0, "hub4/0/Overrides/MaxDischargePower", 0),
    ("system_settings_overvoltage_feedin", GenericOnOff.ON, f"{CGWACS}/OvervoltageFeedIn", 1),
]


@asynccontextmanager
async def writer(lab):
    async with aiohttp.ClientSession(
        connector=aiohttp.TCPConnector(ssl=lab.https_tls)
    ) as session:
        token = await request_pairing_token(lab.host, "vcc", session=session)
    hub = Hub(
        host="127.0.0.1",
        port=lab.port,
        username=token.token_name,
        password=token.password,
        use_ssl=True,
        ssl_context=lab.mqtt_tls,
        update_frequency_seconds=0,
    )
    try:
        async with asyncio.timeout(10):
            await hub.connect()
            await hub.wait_for_first_refresh()
        assert hub.installation_id == "aabbccddeeff"
        yield hub
    finally:
        await hub.disconnect()


def metric(hub, short_id):
    [match] = [
        item
        for device in hub.devices.values()
        for item in device.metrics
        if item.short_id == short_id
    ]
    return match


async def eventually(ready):
    async with asyncio.timeout(5):
        while not ready():
            await asyncio.sleep(0.01)


def traffic(lab):
    """Mosquitto records both delivery and receipt. Count broker ingress only."""
    received = []
    for line in lab.trace:
        if not line.startswith("Received PUBLISH from "):
            continue
        sender = line.split()[3]
        topic = line.split("'")[1]
        if topic.startswith("W/"):
            assert "(d0, q0, r0," in line
        if sender == READER:
            assert topic.startswith("R/") and not topic.endswith("/keepalive")
            assert "(0 bytes)" in line
        received.append((sender, topic))
    return received


def writer_id(lab):
    [sender] = {s for s, topic in traffic(lab) if topic.endswith("/keepalive")}
    assert sender.startswith("victron_mqtt-")
    return sender


@asynccontextmanager
async def connection(lab, client_id):
    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2, client_id=client_id, reconnect_on_failure=False
    )
    client.username_pw_set(lab.username, lab.password)
    client.tls_set_context(lab.mqtt_tls)
    await asyncio.to_thread(client.connect, "127.0.0.1", lab.port)
    client.loop_start()
    try:
        await eventually(client.is_connected)
        yield client
    finally:
        client.disconnect()
        await asyncio.to_thread(client.loop_stop)


async def drop(lab, client_id):
    """Make Mosquitto drop one connection via a brief duplicate-ID login."""
    async with connection(lab, client_id):
        pass


async def verify_shutdown(lab, hub_id, duplicate):
    for client_id in (hub_id, READER):
        expected = 2 if client_id == duplicate else 1
        line = f"Client {client_id} disconnected."
        await eventually(lambda: lab.trace.count(line) == expected)


class Reports:
    """One FIFO per endpoint. Keep raw bytes including zero-length removals."""

    def __init__(self, client, installation):
        self._client = client
        self._installation = installation
        self.by_path = defaultdict(asyncio.Queue)
        self._loop = asyncio.get_running_loop()

    def receive(self, client, userdata, message):
        path = message.topic.split("/", 2)[2]
        self._loop.call_soon_threadsafe(self.enqueue, path, message.payload)

    def enqueue(self, path, payload):
        self.by_path[path].put_nowait(payload)

    @property
    def connected(self):
        return self._client.is_connected()

    def read(self, path):
        if "/" not in path or not self.connected:
            raise ValueError("A targeted read needs an endpoint and a connection")
        result = self._client.publish(f"R/{self._installation}/{path}", b"")
        assert result.rc == mqtt.MQTT_ERR_SUCCESS

    async def payload(self, path):
        return await asyncio.wait_for(self.by_path[path].get(), 3)

    async def value(self, path):
        return json.loads(await self.payload(path))["value"]


@asynccontextmanager
async def reader(lab, hub):
    prefix = f"N/{hub.installation_id}/"
    async with connection(lab, READER) as client:
        raw = Reports(client, hub.installation_id)
        client.on_message = raw.receive
        result, _ = client.subscribe(prefix + "#")
        assert result == mqtt.MQTT_ERR_SUCCESS
        assert await raw.value("system/0/Serial") == hub.installation_id
        yield raw


async def test_raw_reader_preserves_reports_missing_from_hub():
    async with simulator() as lab, writer(lab) as hub, reader(lab, hub) as raw:
        soc = metric(hub, "system_dc_battery_soc")
        updates = []
        soc.on_update = lambda _, value: updates.append(value)
        await lab.control(soc=61)
        await lab.control(soc=61)
        await lab.control(soc=0)
        await lab.control(sample="malformed")
        await lab.control(sample="remove")
        await lab.control(soc=63)
        await eventually(lambda: 63 in updates)
        assert updates == [61, 0, 63]
        assert await raw.value(SOC) == 61
        assert await raw.value(SOC) == 61
        assert await raw.value(SOC) == 0
        malformed = await raw.payload(SOC)
        assert malformed
        with pytest.raises(json.JSONDecodeError):
            json.loads(malformed)
        assert await raw.payload(SOC) == b""
        assert await raw.value(SOC) == 63


async def test_public_writes_and_targeted_reads():
    async with simulator() as lab, writer(lab) as hub, reader(lab, hub) as raw:
        raw.read(RAM)
        assert await raw.value(RAM) is None
        for short_id, command, path, expected in WRITES:
            target = metric(hub, short_id)
            assert isinstance(target, WritableMetric)
            target.set(command)
            assert await raw.value(path) == expected
            raw.read(path)
            assert await raw.value(path) == expected

        publications = traffic(lab)
        hub_id = writer_id(lab)
        assert hub_id != READER
        assert [(sender, topic) for sender, topic in publications if topic.startswith("W/")] == [
            (hub_id, f"W/{hub.installation_id}/{path}") for _, _, path, _ in WRITES
        ]
        assert [topic for sender, topic in publications if sender == READER] == [
            f"R/{hub.installation_id}/{path}" for path in [RAM, *(row[2] for row in WRITES)]
        ]

        await lab.control(write_mode="delay")
        metric(hub, "hub4_ac_grid_setpoint").set(250)
        ram_write = (hub_id, f"W/{hub.installation_id}/{RAM}")
        await eventually(lambda: traffic(lab).count(ram_write) == 2)
        raw.read(RAM)
        assert await raw.value(RAM) == -500
        await lab.control(restart=True)
        assert await raw.value(RAM) is None
        assert await raw.value("hub4/0/Overrides/MaxDischargePower") is None
        assert await raw.value(f"{CGWACS}/AcPowerSetPoint") == 80
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(raw.payload(RAM), 0.8)
        raw.read(RAM)
        assert await raw.value(RAM) is None


async def test_read_overtakes_delayed_write_then_rejection_and_silence():
    async with simulator() as lab, writer(lab) as hub, reader(lab, hub) as raw:
        target = metric(hub, "hub4_ac_grid_setpoint")
        await lab.control(write_mode="delay")
        target.set(250)
        topic = f"W/{hub.installation_id}/{RAM}"
        await eventually(lambda: (writer_id(lab), topic) in traffic(lab))
        raw.read(RAM)
        assert await raw.value(RAM) is None
        assert await raw.value(RAM) == 250

        await lab.control(write_mode="reject")
        target.set(300)
        assert await raw.value(RAM) == 250

        await lab.control(write_mode="timeout")
        target.set(350)
        raw.read(RAM)
        await eventually(lambda: traffic(lab).count((writer_id(lab), topic)) == 3)
        read = (READER, f"R/{hub.installation_id}/{RAM}")
        await eventually(lambda: traffic(lab).count(read) == 2)
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(raw.payload(RAM), 0.8)
        await lab.control(write_mode="normal")
        raw.read(RAM)
        assert await raw.value(RAM) == 250


async def test_dashboard_telemetry_and_sensor_loss():
    async with simulator() as lab, writer(lab) as hub, reader(lab, hub) as raw:
        await lab.control(battery=-80, grid=-90, pv=100, dess=True)
        assert await raw.value("system/0/Dc/Battery/Power") == -80
        assert await raw.value("grid/30/Ac/Power") == -90
        assert await raw.value("system/0/Dc/Pv/Power") == 100
        assert await raw.value("system/0/DynamicEss/Active") == 1
        assert await raw.value("settings/0/Settings/DynamicEss/Mode") == 1
        phase = "system/0/Ac/Grid/L2/Power"
        assert await raw.value(phase) == -30

        await lab.control(phase_loss=True, lost_soc=True)
        assert await raw.payload(phase) == b""
        assert await raw.payload(SOC) == b""
        raw.read(phase)
        raw.read(SOC)
        raw.read(RAM)  # Drain the read stream before restoring the missing endpoints.
        assert await raw.value(RAM) is None
        await lab.control(phase_loss=False, lost_soc=False, grid=36, soc=68)
        assert await raw.value(phase) == 12
        assert await raw.value(SOC) == 68

        await lab.control(online=False)
        assert await raw.payload("system/0/Serial") == b""
        raw.read(SOC)
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(raw.payload(SOC), 0.3)
        await lab.control(online=True, soc=72)
        assert await raw.value("system/0/Serial") == hub.installation_id
        assert await raw.value(SOC) == 72


async def test_dashboard_mqtt_outage_disconnects_both_channels_and_cancels_delayed_write():
    async with simulator() as lab, writer(lab) as hub:
        async with reader(lab, hub) as raw:
            await lab.control(write_mode="delay")
            metric(hub, "hub4_ac_grid_setpoint").set(250)
            topic = f"W/{hub.installation_id}/{RAM}"
            await eventually(lambda: (writer_id(lab), topic) in traffic(lab))
            raw.read(RAM)
            assert await raw.value(RAM) is None

            await lab.control(mqtt_outage=True)
            await eventually(lambda: not hub.connected and not raw.connected)
            with pytest.raises(ConnectionRefusedError):
                async with connection(lab, READER):
                    pytest.fail("The broker still accepts connections")
            state = await lab.control(soc=73)
            assert state["online"] and state["mqtt_outage"]

        await lab.control(mqtt_outage=False)
        await eventually(lambda: hub.connected)
        await eventually(lambda: metric(hub, "system_dc_battery_soc").value == 73)
        async with reader(lab, hub) as recovered:
            recovered.read(RAM)
            assert await recovered.value(RAM) is None
        assert [path for _, path in traffic(lab) if path.startswith("W/")] == [topic]


async def test_loss_of_writer_does_not_queue_or_replay():
    async with simulator() as lab:
        async with writer(lab) as hub, reader(lab, hub) as raw:
            target = metric(hub, "hub4_ac_grid_setpoint")
            target.set(120)
            assert await raw.value(RAM) == 120
            await eventually(lambda: target.value == 120)
            client_id = writer_id(lab)
            await drop(lab, client_id)
            await eventually(lambda: not hub.connected)
            with pytest.raises(NotConnectedError):
                target.set(990)
            raw.read(RAM)
            assert await raw.value(RAM) == 120
            await lab.control(restart=True)
            assert await raw.value(RAM) is None
            await eventually(lambda: hub.connected)
            echo = json.loads(await raw.payload("full_publish_completed"))
            assert echo["full-publish-completed-echo"].startswith(client_id)
            await eventually(lambda: target.value is None)
            assert await raw.value(RAM) is None  # Full publish on reconnect.
            raw.read(RAM)
            assert await raw.value(RAM) is None
        assert not hub.connected and not raw.connected
        await verify_shutdown(lab, client_id, duplicate=client_id)
        assert [topic for _, topic in traffic(lab) if topic.startswith("W/")] == [
            f"W/{hub.installation_id}/{RAM}"
        ]


async def test_loss_of_reader_and_clean_restart():
    async with simulator() as lab:
        async with writer(lab) as hub:
            async with reader(lab, hub) as raw:
                await drop(lab, READER)
                await eventually(lambda: not raw.connected)
                await lab.control(soc=78)
                soc = metric(hub, "system_dc_battery_soc")
                await eventually(lambda: soc.value == 78)
                assert hub.connected
            async with reader(lab, hub) as recovered:
                recovered.read(SOC)
                assert await recovered.value(SOC) == 78
        assert not hub.connected and not recovered.connected
        await verify_shutdown(lab, writer_id(lab), duplicate=READER)
        assert not any(topic.startswith("W/") for _, topic in traffic(lab))


async def test_replaced_certificate_blocks_reader_and_hub_reconnect():
    async with simulator() as lab, writer(lab) as hub:
        async with reader(lab, hub) as raw:
            assert raw.connected
        new_tls = await lab.rotate_mqtt_certificate()
        await drop(replace(lab, mqtt_tls=new_tls), writer_id(lab))
        await eventually(lambda: not hub.connected)
        await eventually(lambda: any("unknown ca" in line.lower() for line in lab.trace))

        with pytest.raises(ssl.SSLCertVerificationError):
            async with reader(lab, hub):
                pytest.fail("Reader accepted a replacement certificate")
        await eventually(lambda: sum("unknown ca" in line.lower() for line in lab.trace) >= 2)
        assert not hub.connected
        # Only the emulator, Hub, reader and deliberate duplicate login succeeded.
        assert sum("New client connected" in line for line in lab.trace) == 4
