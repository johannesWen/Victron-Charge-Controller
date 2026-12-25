"""Disposable local GX. No external addresses or credentials are accepted."""

import asyncio
import hashlib
import secrets
import signal
import socket
import ssl
import subprocess
import sys
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory

import aiohttp
from aiohttp import web

from . import emulator

LOCAL = "127.0.0.1"
UDN = f"uuid:00000000-0000-4000-8000-{emulator.PORTAL_ID}"
DESCRIPTION = f"""<root xmlns="urn:schemas-upnp-org:device-1-0">
  <specVersion><major>1</major><minor>0</minor></specVersion>
  <device>
    <deviceType>urn:schemas-upnp-org:device:Basic:1</deviceType>
    <friendlyName>Simulated GX</friendlyName>
    <manufacturer>Victron Energy</manufacturer>
    <modelName>GX simulator</modelName>
    <serialNumber>{emulator.PORTAL_ID}</serialNumber>
    <UDN>{UDN}</UDN>
    <X_MqttOnLan>1</X_MqttOnLan>
    <X_MqttTokenPairing>1</X_MqttTokenPairing>
  </device>
</root>"""


class _Discovery(asyncio.DatagramProtocol):
    """Reply only to directed SSDP searches. Never join a multicast group."""

    def __init__(self, host):
        self.reply = (
            "HTTP/1.1 200 OK\r\nCACHE-CONTROL: max-age=60\r\nEXT:\r\n"
            f"LOCATION: https://{host}/device.xml\r\n"
            "SERVER: Linux/6 UPnP/1.0 simulator/1\r\nST: upnp:rootdevice\r\n"
            f"USN: {UDN}::upnp:rootdevice\r\n\r\n"
        ).encode()

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        if data.startswith(b"M-SEARCH * HTTP/1.1\r\n") and b"ssdp:discover" in data.lower():
            self.transport.sendto(self.reply, addr)


@dataclass
class Lab:
    port: int
    mqtt_tls: ssl.SSLContext
    https_tls: ssl.SSLContext
    _root: Path = field(repr=False)
    _process: asyncio.subprocess.Process = field(init=False, repr=False)
    host: str = ""
    ssdp_port: int = 0
    anonymous_port: int = 0
    pairing_requests: int = 0
    pairing_open: bool = True
    username: str = "simulator"
    password: str = field(default_factory=secrets.token_urlsafe, repr=False)
    trace: list[str] = field(default_factory=list, repr=False)

    async def rotate_mqtt_certificate(self) -> ssl.SSLContext:
        """Reload Mosquitto in place. Existing clients retain their original trust."""
        new_tls = await asyncio.to_thread(generate_certificate, self._root, "mqtt")
        start = len(self.trace)
        self._process.send_signal(signal.SIGHUP)
        async with asyncio.timeout(3):
            while not any("Reloading config" in line for line in self.trace[start:]):
                await asyncio.sleep(0.01)
        return new_tls

    async def control(self, **changes):
        async with aiohttp.ClientSession(raise_for_status=True) as session:
            async with session.post(
                f"https://{self.host}/control", ssl=self.https_tls, json=changes,
            ) as response:
                return await response.json()


def fingerprint(context: ssl.SSLContext) -> str:
    """Return the SHA-256 pin for the lab's single self-signed certificate."""
    [cert] = context.get_ca_certs(binary_form=True)
    return hashlib.sha256(cert).hexdigest()


def generate_certificate(root: Path, name: str) -> ssl.SSLContext:
    """Write a disposable server key and certificate and return client trust."""
    key, cert = root / f"{name}.key", root / f"{name}.pem"
    subprocess.run(
        [
            "openssl", "req", "-x509", "-newkey", "ec",
            "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", "1",
            "-subj", f"/CN=simulated-{name}", "-addext", f"subjectAltName=IP:{LOCAL}",
            "-keyout", key, "-out", cert,
        ],
        check=True, stderr=subprocess.PIPE,
    )
    return ssl.create_default_context(cafile=cert)


def _broker_config(root, lab, bind):
    users = root / "users"
    users.write_text(f"{lab.username}:{lab.password}\n")
    users.chmod(0o600)
    subprocess.run(["mosquitto_passwd", "-U", users], check=True)
    config = root / "mosquitto.conf"
    config.write_text(
        "per_listener_settings true\n"
        f"listener {lab.port} {bind}\n"
        "allow_anonymous false\n"
        f"password_file {users}\n"
        f"certfile {root}/mqtt.pem\n"
        f"keyfile {root}/mqtt.key\n"
        "log_type all\nlog_dest stderr\nlog_timestamp false\n"
    )
    if lab.anonymous_port:
        with config.open("a") as stream:
            stream.write(f"listener {lab.anonymous_port} {LOCAL}\nallow_anonymous true\n")
    return config


@asynccontextmanager
async def _mqtt(root, lab, bind, gx):
    """Run the broker and GX connection for one interval between outages."""
    config = await asyncio.to_thread(_broker_config, root, lab, bind)
    process = await asyncio.create_subprocess_exec(
        "mosquitto", "-c", config, stderr=asyncio.subprocess.PIPE,
    )
    lab._process = process
    ready = asyncio.Event()

    async def read_trace():
        async for line in process.stderr:
            lab.trace.append(line.decode(errors="replace").strip())
            if len(lab.trace) > 20000:
                del lab.trace[:10000]
            if b" running" in line:
                ready.set()
        ready.set()

    reader = asyncio.create_task(read_trace())
    try:
        await asyncio.wait_for(ready.wait(), timeout=5)
        if reader.done():
            raise RuntimeError("\n".join(lab.trace))
        async with emulator.connect(gx, lab.port, lab.mqtt_tls, lab.username, lab.password):
            yield
    finally:
        if process.returncode is None:
            process.terminate()
        await process.wait()
        await reader


@asynccontextmanager
async def simulator(*, compose=False, anonymous=False, reports=None, omit=(), sync_reports=()):
    """Use ephemeral loopback ports except behind Docker's loopback mappings."""
    if compose and not Path("/.dockerenv").is_file():
        raise RuntimeError("The fixed Compose listeners require Docker")
    bind = "0.0.0.0" if compose else LOCAL
    with TemporaryDirectory() as directory:
        root = Path(directory)
        mqtt_tls = await asyncio.to_thread(generate_certificate, root, "mqtt")
        https_tls = await asyncio.to_thread(generate_certificate, root, "https")
        with socket.socket() as sock:
            sock.bind((LOCAL, 8883 if compose else 0))
            lab = Lab(sock.getsockname()[1], mqtt_tls, https_tls, root)
            if anonymous:
                with socket.socket() as plain:
                    plain.bind((LOCAL, 0))
                    lab.anonymous_port = plain.getsockname()[1]

        async def pair(request):
            lab.pairing_requests += 1
            if not lab.pairing_open:
                raise web.HTTPForbidden()
            form = await request.post()
            if form.get("role") != "homeassistant" or not form.get("device_id", "").isalnum():
                raise web.HTTPForbidden()
            return web.json_response({"token_name": lab.username, "password": lab.password})

        async def describe(request):
            return web.Response(text=DESCRIPTION, content_type="application/xml")

        app = web.Application()
        app.router.add_get("/device.xml", describe)
        app.router.add_post("/auth/generate-token/", pair)
        server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server.load_cert_chain(root / "https.pem", root / "https.key")
        async with AsyncExitStack() as mqtt:
            async def set_outage(outage):
                if outage:
                    await mqtt.aclose()
                else:
                    await mqtt.enter_async_context(_mqtt(root, lab, bind, gx))

            gx = emulator.Emulator(set_outage, sync_reports)
            gx.values.update(reports or {})
            for path in omit:
                gx.values.pop(path, None)
            app.router.add_get("/", emulator.dashboard)
            app.router.add_post("/control", gx.control)
            await set_outage(False)
            runner = web.AppRunner(app)
            await runner.setup()
            try:
                site = web.TCPSite(runner, bind, 8443 if compose else 0, ssl_context=server)
                await site.start()
                lab.host = f"{LOCAL}:{runner.addresses[0][1]}"
                transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
                    lambda: _Discovery(lab.host), local_addr=(bind, 1901 if compose else 0),
                )
                lab.ssdp_port = transport.get_extra_info("sockname")[1]
                try:
                    yield lab
                finally:
                    transport.close()
            finally:
                await runner.cleanup()


async def _dashboard():
    stop = asyncio.Event()
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, stop.set)
    async with simulator(compose=sys.argv[1:] == ["--compose"]) as lab:
        print(f"Simulated GX dashboard https://{lab.host}/")
        print(f"MQTT {LOCAL}:{lab.port}, directed SSDP {LOCAL}:{lab.ssdp_port}")
        for name, context in [("HTTPS", lab.https_tls), ("MQTT", lab.mqtt_tls)]:
            print(f"{name} SHA-256 {fingerprint(context)}")
        await stop.wait()


if __name__ == "__main__":
    asyncio.run(_dashboard())
