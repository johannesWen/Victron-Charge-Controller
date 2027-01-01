"""Local GX session.

Copyright Tomer (tomer-w) and contributors.
Adapted from tomer-w/ha-victron-mqtt, custom_components/victron_mqtt/hub.py
(763a71b3e6260b3c0da63de2c004ea3f50402271, Apache-2.0). Use public Hub APIs
with verified TLS and a second observation-only connection for raw reports.
"""

import asyncio
from collections.abc import Callable, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass
import json
import logging
import re
import ssl
from time import monotonic
from types import MappingProxyType
from typing import Any
from uuid import uuid4

import paho.mqtt.client as mqtt
from victron_mqtt import CannotConnectError, Hub, WritableMetric

from .metrics import ROLES, RUNTIME_GUARD_PATHS, SERVICES, Reading, Reports, Status
from .trust import AuthenticationError, TrustError, mqtt_context

type _Replay = Callable[[Sequence[tuple[str, Reading]]], None]

_WRITABLE = {
    "permanent": "system_ac_power_set_point",
    "ram": "hub4_ac_grid_setpoint",
    "feed_in": "system_ess_max_feed_in_power",
    "hold": "hub4_max_discharge_power",
    "dc_pv": "system_settings_overvoltage_feedin",
}
_SERIAL = "system/0/Serial"
_FIRMWARE = "platform/0/Firmware/Installed/Version"
# Hub leaves Paho's reconnect_delay_set minimum at its default of one second.
_HUB_RECONNECT_DELAY = 1.0


@dataclass(frozen=True)
class GXIdentity:
    """Identity observed during a full publish."""

    installation_id: str
    firmware: str
    model: str = "Unknown"


class UnsupportedFirmware(Exception):
    """The reported firmware does not support this connection method."""


class IdentityError(Exception):
    """The broker did not identify one matching installation."""


async def check_identity(data: Mapping[str, Any]) -> GXIdentity:
    """Check a candidate address once without starting the reconnect supervisor."""
    identity, _ = await inspect_gx(data)
    return identity


async def inspect_gx(data: Mapping[str, Any]) -> tuple[GXIdentity, Reports]:
    """Collect a full read-only preview and close both connections."""
    session = _Session(data, data.get("installation_id"))
    try:
        return await session.start(), session.reports
    finally:
        await session.stop()


class GXClient:
    """Own both channels for one config entry."""

    def __init__(
        self,
        data: Mapping[str, Any],
        *,
        clock: Callable[[], float] = monotonic,
        on_report: Callable[[str, Reading], None] | None = None,
        on_replay: _Replay | None = None,
        on_auth_failed: Callable[[], None] | None = None,
    ) -> None:
        self._data = data
        self._clock = clock
        self._known_guards = set(data.get("runtime_guards", ()))
        self._on_report = on_report
        self._on_replay = on_replay
        self._on_auth_failed = on_auth_failed
        self._expected = data.get("installation_id")
        self._session: _Session | None = None
        self._monitor: asyncio.Task | None = None
        self.identity: GXIdentity | None = None
        self.counters = {"connections": 0, "disconnects": 0, "failed_connections": 0}
        self.last_error: str | None = None

    @property
    def generation(self) -> str | None:
        """Only a synchronized pair of connections can supply evidence."""
        if self._session and self._session.ready:
            return self._session.generation
        return None

    @property
    def channels(self) -> dict[str, bool]:
        """Report transport health separately from synchronization and freshness."""
        session = self._session
        return {
            "hub": bool(session and session.hub and session.hub.connected),
            "observer": bool(session and session._reader.is_connected()),
        }

    def instance(self, role: str) -> str | None:
        """Return the selected service instance for a target."""
        if role not in _WRITABLE:
            return None
        return self._data.get("binding", {}).get(SERVICES[ROLES[role].service])

    def request_read(self, role: str, *, since: float | None = None) -> bool:
        """Check a bound target on the independent observer connection."""
        instance = self.instance(role)
        if not instance or not self.generation:
            return False
        return self._session.request_read(ROLES[role].path.format(instance), since)

    def metric(self, role: str) -> WritableMetric | None:
        """Resolve only allowlisted writable metrics on the bound GX."""
        instance = self.instance(role)
        if not instance or not self._data.get("installation_id") or not self.generation:
            return None
        for device in self._session.hub.devices.values():
            if device.device_id == instance:
                metric = device.get_metric(_WRITABLE[role])
                if isinstance(metric, WritableMetric):
                    return metric
        return None

    @property
    def status(self) -> Status | None:
        """Expose current capabilities of the confirmed service instances."""
        if self._session and self._session.ready:
            return self._session.reports.status(self._data.get("binding", {}))
        return None

    @property
    def snapshot(self) -> Mapping[str, Any] | None:
        """Expose current reports only for a synchronized session."""
        if self._session and self._session.ready:
            return MappingProxyType(self._session.values.copy())
        return None

    async def start(self) -> GXIdentity:
        """Validate once before starting entry-scoped supervision."""
        try:
            identity = await self._open()
        except BaseException:
            await self.stop()
            raise
        self._expected = identity.installation_id
        self._monitor = asyncio.create_task(self._supervise())
        return identity

    async def _open(self) -> GXIdentity:
        self._session = _Session(
            self._data, self._expected, self._clock, self._known_guards.copy(), self._on_report, self._on_replay,
        )
        identity = await self._session.start()
        self.identity = identity
        self.counters["connections"] += 1
        self._known_guards = self._session.reports.known_guards
        self._next_refresh = self._clock() + 5
        return identity

    async def _supervise(self) -> None:
        delay = 1
        while self._session:
            # The public Hub API has a connection flag but no loss callback.
            # Test the flag on every snapshot access as well as between reads.
            while self._session.ready:
                if self._clock() >= self._next_refresh:
                    self._next_refresh = self._session.refresh()
                await asyncio.sleep(0.1)
            if self.counters["connections"] > self.counters["disconnects"]:
                self.counters["disconnects"] += 1
                channels = self.channels
                self.last_error = next(
                    (f"{key}_disconnected" for key, up in channels.items() if not up),
                    "lost_synchronization",
                )
            await self._session.stop()
            await asyncio.sleep(delay)
            try:
                await self._open()
            except (AuthenticationError, TrustError):
                self.counters["failed_connections"] += 1
                self.last_error = "authentication_or_trust"
                await self._session.stop()
                if self._on_auth_failed:
                    self._on_auth_failed()
                return
            except (ConnectionError, IdentityError, UnsupportedFirmware):
                self.counters["failed_connections"] += 1
                self.last_error = "reconnect_failed"
                delay = min(delay * 2, 60)
            else:
                delay = 1

    async def stop(self) -> None:
        """Cancel reconnects and release both clients even during setup."""
        if self._monitor:
            self._monitor.cancel()
            await asyncio.gather(self._monitor, return_exceptions=True)
            self._monitor = None
        if self._session:
            await self._session.stop()
            self._session = None


_gx_logging = ContextVar("gx_logging", default=False)


class _Session:
    """One generation. Callbacks retain only their own generation's state."""

    def __init__(
        self, data: Mapping[str, Any], expected: str | None,
        clock=monotonic, known_guards: set[str] | None = None,
        on_report: Callable[[str, Reading], None] | None = None,
        on_replay: _Replay | None = None,
    ) -> None:
        self._clock = clock
        self._data = data
        self._expected = expected
        self.generation = uuid4().hex
        self._last_read: dict[str, float] = {}
        self._reader = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"vcc-{uuid4().hex}",
            protocol=mqtt.MQTTv5,
            reconnect_on_failure=False,
        )
        self._subscribed = asyncio.Event()
        self._failure: Exception | None = None
        self._tree_mid = None
        self._full = asyncio.Event()
        self.reports = Reports(clock, known_guards)
        self._on_report = on_report
        self._on_replay = on_replay
        self._pending: list[tuple[str, Reading]] | None = []
        self.values: dict[str, Any] = {}
        self.hub: Hub | None = None
        self._ready = False
        self._filtered: set[logging.Logger] = set()
        self._hub_thread: str | None = None

    def _safe_record(self, record: logging.LogRecord) -> bool:
        """Hub logs raw payloads and credentials, including exception chains."""
        if _gx_logging.get() or (self._hub_thread and record.threadName == self._hub_thread):
            return False
        message = record.getMessage()
        if self._expected and self._expected in message:
            return False
        return not any(
            secret and secret in message
            for secret in (self._data.get(key) for key in ("host", "username", "password"))
        )

    @property
    def ready(self) -> bool:
        if not self._ready:
            return False
        # The Hub can disconnect and reconnect on its network thread while HA
        # is busy. After a gap that long, its connected flag can't prove continuity.
        now = monotonic()
        if (
            now - self._last_check >= _HUB_RECONNECT_DELAY
            or not self._reader.is_connected()
            or not self.hub
            or not self.hub.connected
        ):
            self._ready = False
        self._last_check = now
        return self._ready

    async def start(self) -> GXIdentity:
        """Discover the installation before connecting the Hub."""
        try:
            async with asyncio.timeout(20):
                return await self._connect()
        except AuthenticationError:
            raise AuthenticationError("GX MQTT authentication failed") from None
        except ssl.SSLCertVerificationError:
            raise TrustError("GX MQTT certificate verification failed") from None
        except (CannotConnectError, OSError):
            raise ConnectionError("Could not reach GX") from None

    async def _connect(self) -> GXIdentity:
        data = self._data
        reader = self._reader
        username, password = data.get("username"), data.get("password")
        tls = None
        if data["security"] == "plaintext":
            if username or password:
                raise AuthenticationError()
        elif data["security"] in ("pair", "password") and username and password:
            tls = await asyncio.to_thread(mqtt_context, data.get("mqtt_pin"))
            reader.tls_set_context(tls)
            reader.username_pw_set(username, password)
        else:
            raise AuthenticationError()

        loop = asyncio.get_running_loop()

        def connected(client, userdata, flags, reason, properties):
            if reason.is_failure:
                error = AuthenticationError if reason.value in (134, 135) else ConnectionError
                loop.call_soon_threadsafe(self._fail, error())
            else:
                client.subscribe(f"N/+/{_SERIAL}")

        def subscribed(client, userdata, mid, reasons, properties):
            if any(reason.is_failure for reason in reasons):
                loop.call_soon_threadsafe(self._fail, AuthenticationError())
            else:
                loop.call_soon_threadsafe(self._suback, mid)

        reader.on_disconnect = lambda *_: loop.call_soon_threadsafe(self._fail, ConnectionError())
        reader.on_connect = connected
        reader.on_subscribe = subscribed
        reader.on_message = lambda _, __, msg: loop.call_soon_threadsafe(self._receive, msg, self._clock())
        # Paho sets the TLS handshake timeout from keepalive. Cancelling a
        # thread await cannot cancel connect(), so join it before teardown.
        connecting = asyncio.create_task(
            asyncio.to_thread(reader.connect, data["host"], data["port"], keepalive=10)
        )
        try:
            await asyncio.shield(connecting)
        except asyncio.CancelledError:
            await asyncio.gather(connecting, return_exceptions=True)
            raise
        reader.loop_start()
        await self._subscribed.wait()
        if self._failure:
            raise self._failure
        installation = self.values[_SERIAL]
        # Neither runtime guard is in the Hub topic catalogue. Ask after the
        # reader SUBACK, before the Hub initiates the full publish.
        for path in RUNTIME_GUARD_PATHS:
            reader.publish(f"R/{installation}/{path}", b"")

        # Child logger records bypass filters on the package logger.
        self._filtered = logging.getLogger("victron_mqtt").getChildren()
        for logger in self._filtered:
            logger.addFilter(self._safe_record)
        token = _gx_logging.set(True)
        try:
            self.hub = Hub(
                host=data["host"],
                port=data["port"],
                username=username,
                password=password,
                use_ssl=tls is not None,
                ssl_context=tls,
                installation_id=installation,
                update_frequency_seconds=0,
            )
            # Hub's public keepalive echo is <client ID>-<counter>. Identify
            # this Paho worker before its first (possibly payload-only) log.
            try:
                options = json.loads(self.hub.generate_keepalive_options(force=True))
                echo = options["keepalive-options"][0]["full-publish-completed-echo"]
                client = re.fullmatch(r"(victron_mqtt-[a-zA-Z0-9]+-\d+)-\d+", echo)
            except (ValueError, KeyError, TypeError, IndexError):
                client = None
            if not client:
                raise ConnectionError("Cannot identify GX logging thread")
            self._hub_thread = f"paho-mqtt-client-{client[1]}"
            await self.hub.connect()
            await self.hub.wait_for_first_refresh()
        finally:
            _gx_logging.reset(token)
        await self._full.wait()
        if self._failure:
            raise self._failure
        firmware = self.values.get(_FIRMWARE)
        if not isinstance(firmware, str):
            raise UnsupportedFirmware
        match = re.fullmatch(r"v?(\d{1,3})\.(\d{2})(?:[.~-].*)?", firmware)
        minimum = (3, 80) if data["security"] == "pair" else (3, 50)
        if not match or tuple(map(int, match.groups())) < minimum:
            raise UnsupportedFirmware
        self._last_check = monotonic()
        self._ready = True
        if not self.ready:
            raise ConnectionError
        # Reconcile history before any report callback can act on the final snapshot.
        if self._on_replay and self._pending is not None:
            self._on_replay(self._pending)
        # Forward transitions in wire order only after validating this generation.
        if self._on_report and self._pending:
            for path, reading in self._pending:
                if not self.ready:
                    raise ConnectionError
                self._on_report(path, reading)
        self._pending = None
        model = self.values.get("platform/0/ProductName") or self.values.get("system/0/ProductName")
        if not isinstance(model, str) or not re.fullmatch(r"[a-zA-Z0-9 .()+_-]{1,80}", model):
            model = "Unknown"
        return GXIdentity(installation, firmware, model)

    def refresh(self) -> float:
        """Verification reads also refresh their target for five seconds."""
        now = self._clock()
        next_refresh = now + 5
        for path in self.reports.refresh_paths(self._data.get("binding", {})):
            last = self._last_read.get(path)
            if last is None or now >= last + 5:
                self.request_read(path)
            else:
                next_refresh = min(next_refresh, last + 5)
        return next_refresh

    def request_read(self, path: str, since: float | None = None) -> bool:
        if since is not None and self._last_read.get(path, since) > since:
            return True
        result = self._reader.publish(f"R/{self._expected}/{path}", b"")
        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            return False
        self._last_read[path] = self._clock()
        return True

    def _suback(self, mid: int) -> None:
        if mid == self._tree_mid:
            self._subscribed.set()

    def _fail(self, error: Exception) -> None:
        if self._failure:
            return
        self._failure = error
        self._ready = False
        self._subscribed.set()
        self._full.set()

    def _receive(self, message: mqtt.MQTTMessage, received_at: float) -> None:
        if self._failure:
            return
        _, installation, path = message.topic.split("/", 2)
        if message.retain and path != _SERIAL:
            return
        if path == "full_publish_completed":
            self._full.set()
            return
        error = None
        try:
            value = json.loads(message.payload)["value"]
        except (ValueError, KeyError, TypeError):
            self.values.pop(path, None)
            if path == _SERIAL:
                self._fail(IdentityError())
                return
            value = None
            error = "malformed" if message.payload else "removed"
        if path == _SERIAL:
            if not installation or value != installation or self._expected not in (None, value):
                self._fail(IdentityError())
                return
            if self._tree_mid is None:
                self._expected = value
                # Preserve the retain flag even for live publications to an
                # existing subscription. MQTT 3 would strip it at the broker.
                _, self._tree_mid = self._reader.subscribe(
                    f"N/{installation}/#", options=mqtt.SubscribeOptions(retainAsPublished=True)
                )
        if not error:
            self.values[path] = value
        reading = self.reports.record(path, value, received_at, error)
        if reading:
            if self._pending is not None and (self._on_report or self._on_replay):
                self._pending.append((path, reading))
            elif self._on_report and self.ready:
                self._on_report(path, reading)

    async def stop(self) -> None:
        """Release both connections."""
        self._fail(ConnectionError())
        self._reader.on_connect = None
        self._reader.on_subscribe = None
        self._reader.on_message = None
        self._reader.on_disconnect = None
        self._reader.disconnect()
        await asyncio.to_thread(self._reader.loop_stop)
        try:
            if self.hub:
                await self.hub.disconnect()
        finally:
            for logger in self._filtered:
                logger.removeFilter(self._safe_record)
            self._filtered.clear()
