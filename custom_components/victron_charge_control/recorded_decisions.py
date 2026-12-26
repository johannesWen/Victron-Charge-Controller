"""Passive evidence from the running control policy, never a replay."""

import ast
from dataclasses import asdict
from datetime import UTC
from functools import lru_cache, wraps
from uuid import uuid4

from homeassistant.util import dt as dt_util

from .const import ACTION_DISCHARGE, ACTION_IDLE, MODE_OFF
from .persistence import serialize_slots
from .price_formula import parse_formula

_SETTINGS = (
    "control_mode", "charge_allowed", "discharge_allowed", "disable_discharge",
    "min_soc", "max_soc", "soc_hysteresis", "action_confirm_seconds",
    "charge_power", "discharge_power", "idle_setpoint", "setpoint_deadband",
    "min_grid_setpoint", "max_grid_setpoint", "pv_charge_share",
    "grid_import_limit_enabled", "battery_power_control_enabled", "grid_consumer_enabled",
    "grid_feed_in_control_enabled", "grid_feed_in_price_threshold", "control_dc_coupled_feed_in",
    "default_max_grid_feed_in", "reduced_max_grid_feed_in",
    "active_fixed_plan", "replan_hours", "relative_auto_mode", "cheapest_hours", "expensive_hours",
    "charge_price_threshold", "discharge_price_threshold",
    "blocked_charging_hours", "blocked_discharging_hours",
)
_SLOTS = ("charge_hours", "discharge_hours", "pv_charge_hours")
_MAX_PERIODS = 256  # More than two 25-hour days of quarter-hour intervals.


def _origin(context):
    if context:
        if context.origin_event and context.origin_event.event_type == "automation_triggered":
            return "automation"
        if context.user_id and not context.parent_id:
            return "user"
    return "unknown"


@lru_cache(maxsize=8)
def _tariff(formula):
    # Only the validated arithmetic. Even valid source text can contain private comments.
    parse_formula(formula)
    return ast.unparse(ast.parse(formula.strip() or "price", mode="eval"))


def _utc(stamp):
    return stamp.astimezone(UTC).isoformat(timespec="microseconds") if stamp else None


def _settings(c):
    values = {key: getattr(c, key) for key in _SETTINGS}
    values.update(
        recovery_enabled=c._recovery_enabled,
        recovery_offset=c._soc_recovery_offset,
        recovery_target_offset=c._soc_recovery_target_offset,
        fixed_plans={str(n): {key: plan[key] for key in _SLOTS} for n, plan in c.fixed_plans.items()},
        schedule_restored=c._schedule_loaded_from_store,
        buy_tariff_ct_per_kwh=_tariff(c._import_source.formula),
        sell_tariff_ct_per_kwh=_tariff(c._export_source.formula),
    )
    for key in _SLOTS:
        slots = getattr(c, key)
        values[key] = serialize_slots(slots[:_MAX_PERIODS])
        values[key + "_omitted"] = max(0, len(slots) - _MAX_PERIODS)
    return values


def _observe(method):
    """Report a gap instead of propagating an observation failure into control."""
    @wraps(method)
    def observe(self, *args):
        try:
            method(self, *args)
        except Exception:
            self.emit("decision", None)

    return observe


class DecisionRecorder:
    """One local reference per dispatch, including multiple decisions within a sample."""

    def __init__(self, coordinator, emit):
        self.coordinator = coordinator
        self.emit = emit
        self.prefix = uuid4().hex[:16]
        self.count = 0
        self.decision_id = None
        self.revision = None
        self.revisions = 0
        self.values = None
        self.market = {}
        self.price_key = None
        self.forecast = {}
        self.last_auto_plan = None
        self.unsubscribe = None
        self.limits = {}

    def start(self):
        self.coordinator.decision_recorder = self
        self.unsubscribe = self.coordinator.forecast_coordinator.async_add_listener(self.forecast_changed)
        self.forecast_changed()

    def stop(self):
        if self.unsubscribe:
            self.unsubscribe()
        self.coordinator.decision_recorder = None

    @_observe
    def planning(self, instant, buy, sell, charge_threshold, discharge_threshold):
        # The planner may run before the next published price timeline.
        def periods(prices):
            return [
                {"start": _utc(p.start), "end": _utc(p.end), "price_ct_per_kwh": p.price}
                for p in prices[:_MAX_PERIODS]
            ]

        self.last_auto_plan = {
            "planned_at": _utc(instant),
            "buy_threshold_ct_per_kwh": charge_threshold,
            "sell_threshold_ct_per_kwh": discharge_threshold,
            "buy": periods(buy), "sell": periods(sell),
            "buy_omitted": max(0, len(buy) - _MAX_PERIODS),
            "sell_omitted": max(0, len(sell) - _MAX_PERIODS),
        }

    def _refresh_prices(self):
        """Refresh before fast dispatches too, without rebuilding series on each GX report."""
        c = self.coordinator
        sources = (c._import_source, c._export_source)
        key = (
            sources, tuple(state.last_updated if (state := c.hass.states.get(source.entity_id)) else None
                           for source in sources),
            int(dt_util.utcnow().timestamp()) // 900,
        )
        if key == self.price_key:
            return False
        view = c._step_load_epex_view()
        periods = [p for p in view.prices_today + view.prices_tomorrow if "price" in p]
        self.market = {
            "buy_eur_per_kwh": view.eur_per_kwh,
            "sell_eur_per_kwh": view.export_eur_per_kwh,
            "buy_reference_max_ct_per_kwh": view.price_reference_max,
            "sell_reference_min_ct_per_kwh": view.price_reference_min,
            "prices": [{
                "start": p["start_time"], "end": p["end_time"],
                "buy_ct_per_kwh": p.get("import_price", p["price"]),
                "sell_ct_per_kwh": p.get("export_price", p["price"]),
            } for p in periods[:_MAX_PERIODS]],
            "prices_omitted": max(0, len(periods) - _MAX_PERIODS),
        }

        self.price_key = key
        return True

    @_observe
    def forecast_changed(self):
        snapshot = self.coordinator.forecast_coordinator.data
        self.forecast = {
            "forecast_status": snapshot.status,
            "forecast_updated_at": _utc(snapshot.source_updated_at),
            "forecast": [{
                "start": _utc(item.start), "end": _utc(item.end),
                "power_kw": item.power_kw, "lower_kw": item.lower_power_kw, "upper_kw": item.upper_power_kw,
            } for item in snapshot.intervals[:_MAX_PERIODS]],
            "forecast_omitted": max(0, len(snapshot.intervals) - _MAX_PERIODS),
        }
        self.settings(None, "integration" if self.values else "unknown")

    @_observe
    def settings(self, context=None, origin=None):
        self._refresh_prices()
        values = _settings(self.coordinator) | self.market | self.forecast
        values["last_auto_plan"] = self.last_auto_plan
        if self.revision and values == self.values:
            return
        self.revisions += 1
        revision = f"{self.prefix}-r{self.revisions}"
        changes = {
            key: {"old": self.values.get(key), "new": value}
            for key, value in values.items() if self.values and self.values.get(key) != value
        }
        if self.emit("settings", {
            "revision": revision, "origin": origin or _origin(context),
            "values": values, "changes": changes,
        }):
            self.values = values
            self.revision = revision
        else:
            self.revision = None

    @_observe
    def demand(self, soc, gx_minimum, demand, previous, action, latches):
        if self._refresh_prices() or self.revision is None:
            self.settings(None, "integration")
        self.limits = {}
        self.count += 1
        self.decision_id = f"{self.prefix}-d{self.count}"
        c = self.coordinator
        reasons = []
        if demand.mode == MODE_OFF:
            reasons.append("off")
        elif soc is None:
            reasons.append("soc_unavailable")
        elif c._awaiting_recovery_restore:
            reasons.append("awaiting_restoration")
        else:
            if latches.charge_blocked_by_soc:
                reasons.append("max_soc")
            if demand.discharge and latches.discharge_blocked_by_soc:
                reasons.append("min_soc")
            if demand.recovery_target is not None:
                reasons.append("recovery")
            if demand.recovery_paused:
                reasons.append(c._soc_recovery_pause_reason)
        self.current = {
            "reasons": reasons,
            "recovery_pause": c._soc_recovery_pause_reason if demand.recovery_paused else None,
            "recovery_awaiting_restart": c._soc_observations.awaiting_restart,
            "max_released_at": _utc(c._soc_observations.released_at),
            "charge_resume_below_pct": demand.max_soc - demand.hysteresis,
            "full_discharge_above_pct": demand.min_soc + demand.hysteresis,
            "export_cutoff_pct": max(0, demand.min_soc - demand.hysteresis) if demand.has_solar_surplus else demand.min_soc,
            "decision_id": self.decision_id, "revision": self.revision,
            "soc": soc, "gx_minimum_soc": gx_minimum,
            "demand": asdict(demand), "previous_latches": asdict(previous),
            "provisional_action": action, "latches": asdict(latches),
        }

    @_observe
    def target(self, action, setpoint, calculation, price, reduced, targets):
        c = self.coordinator
        reasons = self.current["reasons"]
        if c._pending_action:
            reasons.append("awaiting_confirmation")
        if action == ACTION_DISCHARGE and c._discharge_solar_only:
            reasons.append("solar_only")
        if targets.price_unavailable:
            reasons.append("sell_price_unavailable")
        if self.limits.get("after_feed_in_w") != self.limits.get("unconstrained_w"):
            reasons.append("reduced_feed_in")
        if setpoint != self.limits.get("after_feed_in_w", setpoint):
            reasons.append("min_grid_setpoint" if setpoint == c.min_grid_setpoint else "max_grid_setpoint")
        now = dt_util.utcnow()
        battery, grid = c.feedback_reports
        meter = c._site_grid_report if c.grid_import_limit_status != "grid_meter_unavailable" else None
        load = c._site_load
        if c.grid_import_limit_status not in ("inactive", "disabled"):
            reasons.append(c.grid_import_limit_status if c._grid_charge_paused else "measured_import")
        if battery and "site_load_w" not in calculation and "meter_fallback_w" not in calculation:
            reasons.append("battery_feedback")
        elif c.battery_feedback_status == "fallback":
            reasons.append("feedback_unavailable")
        if c.grid_consumer_offset and not calculation["grid_consumer_w"]:
            reasons.append("grid_consumer_suppressed")
        self.current.update({
            "confirmed_action": c._last_published_action,
            "pending_action": c._pending_action,
            "pending_since": _utc(c._pending_action_since),
            "confirmation_seconds": c.action_confirm_seconds,
            "feedback_source": c.feedback_source,
            "feedback_status": c.battery_feedback_status,
            "battery_w": battery.watts if battery else None,
            "battery_age_seconds": max(0, (now - battery.reported).total_seconds()) if battery else None,
            "feedback_grid_w": grid.watts if grid else None,
            "grid_age_seconds": max(0, (now - grid.reported).total_seconds()) if grid else None,
            "next_feedback_at": _utc(c._battery_next_sample),
            "meter_w": meter.watts if meter else None,
            "meter_age_seconds": max(0, (now - meter.reported).total_seconds()) if meter else None,
            "import_status": c.grid_import_limit_status,
            "estimated_load_range_w": [load.watts.low, load.watts.high] if load else None,
            "charge_allowance_w": c.estimated_charge_w,
            "import_pause_since": _utc(c._grid_headroom_pause_at),
            "solar_surplus_mean_w": c._solar_surplus_mean,
            "grid_consumer_offset_w": c.grid_consumer_offset,
            "grid_consumer_pending": c._grid_consumer_timer is not None,
            "requested_setpoint_w": setpoint,
            "sell_ct_per_kwh": price, "reduced_feed_in": reduced,
            "effective_deadband_w": targets.deadband,
            "unconstrained_w": setpoint, **self.limits,
            "calculation": calculation,
        })

    @_observe
    def dispatch(self, action, setpoint, accepted):
        c = self.coordinator
        if not accepted:
            self.current["reasons"].append("watchdog" if c._control.latched else "dispatch_blocked")
        self.emit("decision", {
            **self.current,
            "desired_action": action if accepted else ACTION_IDLE,
            "dispatch": action if accepted and c.control_mode != MODE_OFF else None,
            "target_setpoint_w": setpoint if accepted else c.idle_setpoint,
        })
