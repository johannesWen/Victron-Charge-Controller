"""Passive diagnostics. Only selected, typed measurements can reach the recorder."""

from bisect import bisect_right
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from functools import wraps
from math import isfinite

from homeassistant.core import callback
from homeassistant.helpers.event import async_track_state_change_event, async_track_state_report_event
from homeassistant.util import dt as dt_util

from .const import CONTROL_MODES
from .coordinator import MAX_POWER_REPORT_AGE, PowerReport, VictronChargeControlCoordinator
from .forecast import ForecastSnapshot
from .gx_trace import GXTrace
from .victron.metrics import MISSING, ROLES, SERVICES, Reading, Reports, Status, grid_power


PHASE_ROLES = ("phases", "L1", "L2", "L3")


def _utc(stamp: datetime | None) -> str | None:
    return stamp.astimezone(UTC).isoformat(timespec="microseconds") if stamp else None


def _value(value, unit="", *, source="controller", state=None, reported=None, received=None, age=None):
    if isinstance(value, float) and not isfinite(value):
        value, state = None, "invalid"
    return {
        "value": value,
        "unit": unit,
        "source": source,
        "state": state or ("valid" if value is not None else "missing"),
        "reported_at": _utc(reported),
        "received_at": _utc(received),
        "age_seconds": round(max(0, age), 6) if age is not None else None,
    }


def _external(role, state, stamp):
    unit = "kWh" if role in ("import", "export") else "W"
    age = dt_util.utcnow() - stamp if stamp else None
    value = None
    if state is None:
        quality = "removed" if stamp else "missing"
    elif state.state in ("unknown", "unavailable"):
        quality = "unavailable"
    elif role == "grid_power" and not timedelta() <= age <= MAX_POWER_REPORT_AGE:
        quality = "stale"
    else:
        supplied = state.attributes.get("unit_of_measurement")
        try:
            number = float(state.state)
            if role in ("grid_power", "grid_consumer_power") and supplied == "kW":
                supplied = "W"
                number *= 1000
            if supplied == unit and (unit != "kWh" or number >= 0):
                value = number
        except (ValueError, OverflowError):
            pass
        quality = "valid" if value is not None else "invalid"
    return _value(
        value, unit, source="ha", state=quality, reported=stamp, received=stamp,
        age=age.total_seconds() if age is not None else None,
    )


def _feedback(report: PowerReport | None, source: str) -> dict:
    if report is None:
        return _value(None, "W", state="inactive")
    return _value(
        report.watts, "W", source=source, received=report.reported,
        reported=report.reported if source == "ha" else None,
        age=(dt_util.utcnow() - report.reported).total_seconds(),
    )


def _forecast(snapshot: ForecastSnapshot) -> dict:
    # The cache contains at most two local days of ordered half-hour intervals.
    now = dt_util.utcnow()
    stamp = snapshot.source_updated_at
    watts = None
    quality = {
        "disabled": "inactive", "not_detected": "missing", "stale": "stale",
        "invalid_data": "invalid",
    }.get(snapshot.status, "unavailable")
    if snapshot.usable:
        index = bisect_right(snapshot.intervals, now, key=lambda item: item.start) - 1
        if index >= 0 and now < snapshot.intervals[index].end:
            watts = snapshot.intervals[index].power_kw * 1000
            quality = "valid"
    return _value(
        watts, "W", source="forecast", state=quality, reported=stamp,
        age=(now - stamp).total_seconds() if stamp else None,
    )


def _observer(collect):
    """Keep observation failures out of control and count them as lost events."""
    @callback
    @wraps(collect)
    def observe(self, *args):
        try:
            if event := collect(self, *args):
                self.on_change(event)
        except Exception:
            self.on_change(None)

    return observe


class Measurements:
    """Observe the integration's existing inputs only during an active recording."""

    def __init__(
        self, coordinator: VictronChargeControlCoordinator, on_change: Callable[[dict | None], None],
        on_event: Callable[[str, dict | None], None],
    ) -> None:
        self.coordinator = coordinator
        self.runtime = coordinator.config_entry.runtime_data
        binding = coordinator.config_entry.data.get("binding", {})
        source = "external" if coordinator.grid_power_entity else binding.get("grid_source")
        self.grid_source = source if source in ("meter", "phases", "external", "none") else None
        count = binding.get("phase_count")
        self.phase_count = int(count) if source == "phases" and count in ("1", "3") else None
        self.binding = binding
        self.phases = Reports(self.runtime.control.now)
        self.on_change = on_change
        self.trace = GXTrace(coordinator, on_event, self._power)

        self.external = {
            role: entity for role, entity in (
                ("grid_power", coordinator.grid_power_entity),
                ("grid_consumer_power", coordinator.grid_consumer_entity),
                ("solar_surplus", coordinator.solar_surplus_entity),
                ("import", coordinator.grid_consumption_entity),
                ("export", coordinator.grid_feed_in_energy_entity),
            ) if entity
        }
        self.removed = {}
        self.unsubscribe = []
        self.previous = None
        self.roles = {
            definition.path.format(binding.get(SERVICES.get(definition.service))): role
            for role, definition in ROLES.items() if role not in self.external
        }

    def start(self) -> None:
        if self.external:
            for track in (async_track_state_change_event, async_track_state_report_event):
                self.unsubscribe.append(track(self.coordinator.hass, set(self.external.values()), self._state))
        self.unsubscribe.append(self.coordinator.async_add_listener(self._updated))
        self.unsubscribe.append(self.coordinator.forecast_coordinator.async_add_listener(self._updated))
        self.runtime.report_observer = self._report
        self.runtime.control.commands.trace = self.trace
        self.runtime.control.on_safety = self.trace.safety
        self.trace.safety(self.runtime.status)
        for command in self.runtime.control.commands.latest.values():
            self.trace("existing", command)

    def stop(self) -> None:
        self.runtime.control.on_safety = None
        self.runtime.control.commands.trace = None
        self.runtime.report_observer = None
        for unsubscribe in self.unsubscribe:
            unsubscribe()

    @_observer
    def _state(self, event):
        state = event.data["new_state"]
        entity = event.data["entity_id"]
        # last_reported on the mutable State may already describe a later event.
        stamp = event.data.get("last_reported", event.time_fired)
        if state is None:
            self.removed[entity] = stamp
        return {
            role: _external(role, state, stamp)
            for role, source in self.external.items() if source == entity
        }

    @_observer
    def _report(self, path: str, reading: Reading) -> dict | None:
        # Use the actual observation, even if a later report is already cached.
        if (role := self.roles.get(path)) is None:
            return None
        event = {role: self._gx(role, reading, True)}
        if self.grid_source == "meter" and role == "meter_power":
            event["grid_power"] = event[role]
        elif self.grid_source == "phases" and role in PHASE_ROLES:
            # During synchronization the client cache already holds later reports.
            self.phases.readings[path] = reading
            delivered = {key: self.phases.read(key) for key in PHASE_ROLES}
            event["grid_power"] = self._gx("grid_power", grid_power(self.binding, delivered), True)
        return event

    def _gx(self, role: str, reading: Reading, connected: bool) -> dict:
        stamp = reading.received_at
        state = "invalid" if reading.state == "malformed" else reading.state
        return _value(
            reading.value, "W" if role == "grid_power" else ROLES[role].unit,
            source="gx", state=state if connected else "disconnected",
            received=self.coordinator.gx_report_time(stamp) if stamp is not None else None,
            age=self.runtime.control.now() - stamp if stamp is not None else None,
        )

    def _power(self, status: Status | None) -> dict:
        battery = self._gx("battery_power", status.readings["battery_power"] if status else MISSING, bool(status))
        if entity := self.external.get("grid_power"):
            state = self.coordinator.hass.states.get(entity)
            grid = _external("grid_power", state, state.last_reported if state else self.removed.get(entity))
        else:
            grid = self._gx("grid_power", status.grid_power if status else MISSING, bool(status))
        return {"battery_power": battery, "grid_power": grid}

    def _derived(self, status: Status | None) -> dict:
        coordinator = self.coordinator
        data = coordinator.data
        forecast = coordinator.forecast_coordinator.data
        channels = self.runtime.channels
        feedback = coordinator.feedback_source
        battery, grid = coordinator.feedback_reports
        return {
            "mode": _value(coordinator.control_mode if coordinator.control_mode in CONTROL_MODES else None),
            "min_soc": _value(coordinator.min_soc, "%"),
            "max_soc": _value(coordinator.max_soc, "%"),
            "soc_hysteresis": _value(coordinator.soc_hysteresis, "%"),
            "min_grid_setpoint": _value(coordinator.min_grid_setpoint, "W"),
            "max_grid_setpoint": _value(coordinator.max_grid_setpoint, "W"),
            "desired_action": _value(data.desired_action),
            "target_setpoint": _value(data.target_setpoint, "W"),
            "guards_clear": _value(status.guards.clear if status else None, state=None if status else "disconnected"),
            "gx_connected": _value(bool(status)),
            "hub_connected": _value(channels["hub"]),
            "observer_connected": _value(channels["observer"]),
            "feedback_battery_power": _feedback(battery, "gx"),
            "feedback_grid_power": _feedback(grid, "ha" if coordinator.grid_power_entity else "gx"),
            "feedback_status": _value(coordinator.battery_feedback_status),
            "feedback_source": _value(feedback, state=None if feedback else "inactive"),
            "grid_consumer_offset": _value(coordinator.grid_consumer_offset, "W"),
            "grid_energy_import": _value(data.grid_energy_import, "kWh"),
            "grid_energy_export": _value(data.grid_energy_export, "kWh"),
            "grid_energy_cost": _value(data.grid_energy_cost, "EUR"),
            "grid_energy_revenue": _value(data.grid_energy_revenue, "EUR"),
            "buy_price": _value(data.current_price_eur_per_kwh, "EUR/kWh"),
            "sell_price": _value(data.export_price_eur_per_kwh, "EUR/kWh"),
            "solar_surplus_mean": _value(data.solar_surplus_mean, "W"),
            "forecast_status": _value(forecast.status),
            "pv_forecast": _forecast(forecast),
        }

    @_observer
    def _updated(self) -> dict:
        status = self.runtime.status
        current = self._derived(status)
        changed = {
            role: item for role, item in current.items()
            if any(item[key] != self.previous[role][key] for key in ("value", "state", "reported_at", "received_at"))
        }
        if "gx_connected" in changed:
            # Missing inputs in the replacement session are no longer disconnected.
            changed.update(self._native(status))
            if not status:
                self.phases.readings.clear()
        # Reports (including equal values) record recovery. Expiry has no report
        # of its own, so observe it independently on existing controller updates.
        stale = set()
        if status:
            readings = status.readings
            if "grid_power" not in self.external:
                readings = readings | {"grid_power": status.grid_power}
            for role, reading in readings.items():
                if role not in self.external and reading.state == "stale":
                    stale.add(role)
                    if role not in self.stale:
                        changed[role] = self._gx(role, reading, True)
        if entity := self.external.get("grid_power"):
            state = self.coordinator.hass.states.get(entity)
            if state and (grid := _external("grid_power", state, state.last_reported))["state"] == "stale":
                stale.add("grid_power")
                if "grid_power" not in self.stale:
                    changed["grid_power"] = grid
        self.stale = stale
        self.previous = current
        return changed

    def _native(self, status: Status | None) -> dict:
        data = {
            role: self._gx(role, status.readings[role] if status else MISSING, bool(status))
            for role in self.roles.values()
        }
        if "grid_power" not in self.external:
            data["grid_power"] = self._gx("grid_power", status.grid_power if status else MISSING, bool(status))
        return data

    def snapshot(self) -> dict:
        status = self.runtime.status
        current = self._derived(status)
        data = {
            **current,
            **self._native(status),
            "grid_source": _value(self.grid_source),
            "phase_count": _value(self.phase_count),
            "grid_consumer_power": _value(None, "W", source="ha", state="inactive"),
            "solar_surplus": _value(None, "W", source="ha", state="inactive"),
            "last_communication": _value(_utc(self.runtime.last_communication)),
        }
        for role, entity in self.external.items():
            state = self.coordinator.hass.states.get(entity)
            data[role] = _external(role, state, state.last_reported if state else self.removed.get(entity))
        if self.previous is None:
            self.previous = current
            if status and self.grid_source == "phases":
                self.phases.readings.update({ROLES[role].path: status.readings[role] for role in PHASE_ROLES})
            self.stale = {role for role, item in data.items() if item["state"] == "stale"}
        return data
