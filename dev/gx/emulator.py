"""A single simulated Venus OS installation on the lab's loopback broker."""

import asyncio
import json
import ssl
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from aiohttp import web
import paho.mqtt.client as mqtt

PORTAL_ID = "aabbccddeeff"
SERIAL = "system/0/Serial"
SOC = "system/0/Dc/Battery/Soc"
PHASES = [f"system/0/Ac/Grid/L{i}/Power" for i in range(1, 4)]

SETTINGS = "settings/0/Settings/CGwacs"
OVERRIDES = {
    "hub4/0/Overrides/MaxDischargePower": None,
    "hub4/0/Overrides/Setpoint": None,
}
WRITABLE = {
    **OVERRIDES,
    f"{SETTINGS}/AcPowerSetPoint": 50,
    f"{SETTINGS}/MaxFeedInPower": -1,
    f"{SETTINGS}/OvervoltageFeedIn": 0,
}


def is_number(value):
    return type(value) in (int, float) and -sys.float_info.max <= value <= sys.float_info.max


def valid_control(key, value):
    if key == "firmware":
        return isinstance(value, str)
    if key == "phase_count":
        return type(value) is int and value in (1, 3)
    if key in ("soc", "grid", "battery", "pv"):
        return is_number(value) and (key != "soc" or 0 <= value <= 100)
    if key in ("dess", "online", "mqtt_outage", "lost_soc", "phase_loss", "restart"):
        return isinstance(value, bool)
    if key == "write_mode":
        return value in ("normal", "delay", "reject", "timeout")
    return key == "sample" and value in ("malformed", "remove")


class Emulator:
    def __init__(self, set_outage, sync_reports=()):
        self.sync_reports = sync_reports
        self.set_outage = set_outage
        self.lock = asyncio.Lock()
        self.client = None
        self.pending = set()
        self.state = dict(
            soc=65, battery=0, grid=300, pv=500, dess=False,
            online=True, mqtt_outage=False, lost_soc=False, phase_loss=False, write_mode="normal",
        )
        self.values = {
            SERIAL: PORTAL_ID,
            "platform/0/Firmware/Installed/Version": "v3.85",
            "system/0/Ac/Grid/NumberOfPhases": 3,
            **WRITABLE,
            **self.telemetry(self.state),
        }

    def telemetry(self, keys):
        state = self.state
        values = {}
        if "firmware" in keys:
            values["platform/0/Firmware/Installed/Version"] = state["firmware"]
        if "soc" in keys or "lost_soc" in keys:
            values[SOC] = state["soc"]
        if "battery" in keys:
            values["system/0/Dc/Battery/Power"] = state["battery"]
        if "pv" in keys:
            values["system/0/Dc/Pv/Power"] = state["pv"]
        if "grid" in keys or "phase_loss" in keys:
            values["grid/30/Ac/Power"] = state["grid"]
            values.update(dict.fromkeys(PHASES, state["grid"] / 3))
        if "dess" in keys:
            values["system/0/DynamicEss/Active"] = int(state["dess"])
            values["settings/0/Settings/DynamicEss/Mode"] = int(state["dess"])
        return values

    async def control(self, request):
        try:
            changes = await request.json()
        except ValueError as exc:
            raise web.HTTPBadRequest() from exc
        if not isinstance(changes, dict) or not all(
            valid_control(k, v) for k, v in changes.items()
        ):
            raise web.HTTPBadRequest()
        async with self.lock:
            outage = changes.get("mqtt_outage", self.state["mqtt_outage"])
            if outage != self.state["mqtt_outage"]:
                await self.set_outage(outage)
            return self.apply_controls(changes)

    def apply_controls(self, changes):
        restart = changes.pop("restart", False)
        was_online = self.state["online"]
        sample = changes.pop("sample", None)
        phase_count = changes.pop("phase_count", None)
        self.state.update(changes)
        updates = self.telemetry(changes)
        if phase_count is not None:
            # Advertise topology independently of L1–L3, including on later reads.
            updates["system/0/Ac/Grid/NumberOfPhases"] = phase_count
        for key, path in (("lost_soc", SOC), ("phase_loss", PHASES[1])):
            if self.state[key]:
                updates.pop(path, None)
                self.values.pop(path, None)
                if self.client and self.state["online"] and (key in changes or not was_online):
                    self.client.publish(f"N/{PORTAL_ID}/{path}", b"")
        self.values.update(updates)
        if restart:
            self.values.update(OVERRIDES)
        if restart or not self.state["online"]:
            self.cancel_pending()
        if not self.client:
            return web.json_response(self.state)
        if not self.state["online"]:
            if was_online:
                self.client.publish(f"N/{PORTAL_ID}/{SERIAL}", b"", retain=True)
            return web.json_response(self.state)

        reports = self.values if restart or not was_online else updates
        for path in reports:
            self.report(path)
        if sample:
            payload = b"{" if sample == "malformed" else b""
            self.client.publish(f"N/{PORTAL_ID}/{SOC}", payload)
        return web.json_response(self.state)

    def report(self, path):
        self.client.publish(
            f"N/{PORTAL_ID}/{path}", json.dumps({"value": self.values[path]}),
            retain=path == SERIAL,
        )

    def cancel_pending(self):
        for handle in self.pending:
            handle.cancel()
        self.pending.clear()

    def write(self, path, value):
        def apply():
            self.values[path] = value
            self.report(path)

        def delayed():
            self.pending.remove(handle)
            apply()

        match self.state["write_mode"]:
            case "reject":
                self.report(path)
            case "delay":
                handle = asyncio.get_running_loop().call_later(0.6, delayed)
                self.pending.add(handle)
            case "normal":
                apply()

    def receive(self, message):
        if not self.client or not self.state["online"] or message.retain:
            return
        try:
            operation, _, path = message.topic.split("/", 2)
            payload = json.loads(message.payload or b"{}")
        except ValueError:
            return
        if not isinstance(payload, dict):
            return
        if path in WRITABLE and self.state["write_mode"] == "timeout":
            return
        if operation == "W":
            if path in WRITABLE and is_number(payload.get("value")):
                self.write(path, payload["value"])
        elif path == "keepalive":
            options = payload.get("keepalive-options", [])
            if not isinstance(options, list):
                return
            if "suppress-republish" not in options:
                for key, value in self.sync_reports:
                    self.client.publish(f"N/{PORTAL_ID}/{key}", json.dumps({"value": value}))
                for key in self.values:
                    self.report(key)
            echo = next((item for item in options if isinstance(item, dict)), {})
            self.client.publish(f"N/{PORTAL_ID}/full_publish_completed", json.dumps(echo))
        elif path in self.values and not message.payload:
            self.report(path)


async def dashboard(request):
    return web.FileResponse(Path(__file__).resolve().with_name("dashboard.html"))


@asynccontextmanager
async def connect(
    gx: Emulator, port: int, tls: ssl.SSLContext, username: str, password: str
):
    """Wait for broker subscriptions before allowing clients to connect."""
    loop = asyncio.get_running_loop()
    ready = asyncio.Event()
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="gx-emulator")
    client.username_pw_set(username, password)
    client.tls_set_context(tls)

    def connected(client, userdata, flags, reason, properties):
        client.subscribe([(f"{op}/{PORTAL_ID}/#", 0) for op in ("R", "W")])

    def announce():
        if gx.state["online"]:
            gx.report(SERIAL)
        ready.set()

    def subscribed(client, userdata, mid, reasons, properties):
        if not any(reason.is_failure for reason in reasons):
            loop.call_soon_threadsafe(announce)

    client.on_connect = connected
    client.on_subscribe = subscribed
    client.on_message = lambda _, data, msg: loop.call_soon_threadsafe(gx.receive, msg)
    await asyncio.to_thread(client.connect, "127.0.0.1", port)
    gx.client = client
    client.loop_start()
    try:
        await asyncio.wait_for(ready.wait(), 5)
        yield
    finally:
        gx.client = None
        gx.cancel_pending()
        client.disconnect()
        await asyncio.to_thread(client.loop_stop)
