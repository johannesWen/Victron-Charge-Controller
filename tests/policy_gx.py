"""Translate v2 regression fixture inputs into isolated GX reports and wire traffic."""

from time import monotonic
from types import SimpleNamespace
from unittest.mock import MagicMock

from homeassistant.core import callback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util import dt as dt_util

from custom_components.victron_charge_control.victron.control import Control
from custom_components.victron_charge_control.victron.metrics import ROLES

from .test_gx_control import GX

SOURCES = {
    "soc": "sensor.battery_soc", "minimum_soc": "number.gx_minimum_soc",
    "battery_power": "sensor.battery_power", "ram": "number.ac_grid_setpoint",
    "permanent": "number.grid_setpoint", "feed_in": "number.max_grid_feed_in",
    "hold": "number.max_discharge_power", "dc_pv": "switch.dc_pv_feed_in",
}


class PolicyGX(GX):
    """Use the real guard and echo successful writes into the v2 fixture state map."""

    startup_peak = None
    restart_after_peak = False
    cap = 50000
    step = 1
    snapshot = {}

    def __init__(self, hass, data, on_report=None):
        self.fail = set()
        self.lost = set()
        self.defer = set()
        self.saving = None
        self.hass = hass
        self.mock = isinstance(hass, MagicMock)
        self.on_report = on_report
        self.battery_power_configured = False
        self.binding = data.get("binding", {"settings": "0", "hub4": "0"})
        self.sources = SOURCES.copy()
        for role, key in (
            ("minimum_soc", "gx_minimum_soc_entity"), ("battery_power", "battery_power_entity"),
            ("hold", "max_discharge_power_entity"), ("dc_pv", "dc_coupled_pv_feed_in_entity"),
        ):
            if data.get(key):
                self.sources[role] = data[key]
        super().__init__()
        if self.mock:
            self.control = Control(self, {}, self.save, lambda: None, clock=self.clock)

    async def save(self, data):
        if self.saving:
            started, release = self.saving
            started.set()
            await release.wait()
        await super().save(data)

    def clock(self):
        return self.hass.loop.time() + self.now if self.mock else monotonic()

    def _record(self, role, state):
        value = state.state if state else None
        stamp = self.clock()
        if role == "battery_power":
            self.battery_power_configured = True
        if role == "battery_power" and state:
            unit = state.attributes.get("unit_of_measurement")
            if unit not in ("W", "kW"):
                value = None
            stamp -= (dt_util.utcnow() - state.last_reported).total_seconds()
        if role == "minimum_soc" and state and state.attributes.get("unit_of_measurement") != "%":
            value = None
        if role == "dc_pv":
            value = {"on": 1, "off": 0}.get(value)
        try:
            value = float(value)
            if role == "battery_power" and unit == "kW":
                value *= 1000
        except (ValueError, TypeError):
            if value in ("unknown", "null"):
                value = None
        return self.reports.record(ROLES[role].path.format("0"), value, stamp)

    @property
    def status(self):
        if not self.generation:
            return None
        now = self.clock()
        for key in ("hub_mode", "battery_life", "dess_mode", "dess_active", *(f"slot_{i}" for i in range(5))):
            path = ROLES[key].path.format("0")
            self.reports.record(path, self.reports.readings[path].value, now)
        if self.mock:
            for role, name in self.sources.items():
                state = self.hass.states.get(name)
                if state is not None and not isinstance(state, MagicMock):
                    self._record(role, state)
                elif role == "battery_power":
                    self._record(role, None)
        return self.reports.status(self.binding)

    @property
    def channels(self):
        return {"hub": bool(self.generation), "observer": bool(self.generation)}

    def request_read(self, role, *, since=None):
        if not self.mock and role not in self.defer:
            def echo():
                reading = self._record(role, self.hass.states.get(self.sources[role]))
                self.on_report(ROLES[role].path.format("0"), reading)
            self.hass.loop.call_soon(echo)
        return super().request_read(role, since=since)

    def metric(self, role):
        def write(value):
            if role == "dc_pv":
                value = value.value[0]
            if role in self.fail:
                raise OSError("Simulated GX publish failure")
            self.writes.append((role, value))
            if role in self.defer:
                return
            name = self.sources[role]
            text = ("on" if value else "off") if role == "dc_pv" else str(value)
            if self.mock:
                from .conftest import MockState

                self.now += 1e-9
                states = getattr(self.hass.states.get.side_effect, "__self__", None)
                if isinstance(states, dict):
                    states[name] = MockState(text)
                self.reports.record(ROLES[role].path.format("0"), value, self.clock())
            else:
                self.hass.states.async_set(name, text)
                self._record(role, self.hass.states.get(name))
            if role in self.lost:
                raise OSError("Uncertain publication")
        return SimpleNamespace(
            min_value=-50000, max_value=self.cap if role == "ram" else 50000, step=self.step,
            set=write,
        )

    async def start(self):
        if self.startup_peak is not None:
            path = ROLES["soc"].path
            self.on_report(path, self.reports.record(path, self.startup_peak, self.clock()))
            if self.restart_after_peak:
                self.generation = "reconnected"
        for role, name in self.sources.items():
            if state := self.hass.states.get(name):
                reading = self._record(role, state)
                if self.startup_peak is not None or role == "battery_power":
                    self.on_report(ROLES[role].path.format("0"), reading)

        @callback
        def changed(event):
            role = next(k for k, name in self.sources.items() if name == event.data["entity_id"])
            reading = self._record(role, event.data["new_state"])
            path = ROLES[role].path.format("0")
            if role in ("ram", "permanent", "hold", "feed_in", "dc_pv"):
                self.hass.loop.call_soon(self.on_report, path, reading)
            else:
                self.on_report(path, reading)

        self.unsubscribe = async_track_state_change_event(self.hass, list(self.sources.values()), changed)

    async def stop(self):
        self.unsubscribe()
