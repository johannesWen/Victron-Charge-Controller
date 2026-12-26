"""Portable recording fields. Recheck stored evidence before sharing either variant."""

from datetime import datetime
import re
from zoneinfo import ZoneInfo

from .const import CONTROL_MODES, MAX_FIXED_PLANS
from .diagnostics import filtered_identity
from .incidents import TRIGGERS
from .recorded_decisions import _SETTINGS, _SLOTS, _tariff
from .victron.control import _stop_reason
from .victron.metrics import ROLES

READINGS = tuple(sorted({
    *ROLES, "grid_power", "grid_source", "phase_count", "last_communication", "grid_consumer_power",
    "solar_surplus", "mode", "min_soc", "max_soc", "soc_hysteresis", "min_grid_setpoint", "max_grid_setpoint",
    "desired_action", "target_setpoint", "guards_clear", "gx_connected", "hub_connected", "observer_connected",
    "feedback_battery_power", "feedback_grid_power", "feedback_status", "feedback_source", "grid_consumer_offset",
    "grid_energy_import", "grid_energy_export", "grid_energy_cost", "grid_energy_revenue", "buy_price",
    "sell_price", "solar_surplus_mean", "forecast_status", "pv_forecast",
}))
READING = ("value", "state", "unit", "source", "reported_at", "received_at", "age_seconds")
_SETTINGS_FIELDS = {
    *_SETTINGS, *_SLOTS, *(key + "_omitted" for key in _SLOTS),
    "recovery_enabled", "recovery_offset", "recovery_target_offset", "fixed_plans", "schedule_restored",
    "buy_tariff_ct_per_kwh", "sell_tariff_ct_per_kwh", "buy_eur_per_kwh", "sell_eur_per_kwh",
    "buy_reference_max_ct_per_kwh", "sell_reference_min_ct_per_kwh", "prices", "prices_omitted",
    "forecast_status", "forecast_updated_at", "forecast", "forecast_omitted", "last_auto_plan",
}
_FIELDS = {
    "baseline": READINGS, "sample": READINGS, "change": READINGS, "measured": READINGS,
    **dict.fromkeys(READINGS, READING),
    "settings": ("revision", "origin", "values", "changes"),
    "changes": _SETTINGS_FIELDS, "values": _SETTINGS_FIELDS,
    "fixed_plans": {str(i) for i in range(1, MAX_FIXED_PLANS + 1)},
    **{str(i): _SLOTS for i in range(1, MAX_FIXED_PLANS + 1)},
    "last_auto_plan": ("planned_at", "buy_threshold_ct_per_kwh", "sell_threshold_ct_per_kwh",
                       "buy", "sell", "buy_omitted", "sell_omitted"),
    "buy": ("start", "end", "price_ct_per_kwh"), "sell": ("start", "end", "price_ct_per_kwh"),
    "prices": ("start", "end", "buy_ct_per_kwh", "sell_ct_per_kwh"),
    "forecast": ("start", "end", "power_kw", "lower_kw", "upper_kw"),
    "decision": (
        "decision_id", "revision", "reasons", "recovery_pause", "recovery_awaiting_restart", "max_released_at",
        "charge_resume_below_pct", "full_discharge_above_pct", "export_cutoff_pct", "soc", "gx_minimum_soc",
        "demand", "previous_latches", "provisional_action", "latches", "confirmed_action", "pending_action",
        "pending_since", "confirmation_seconds", "feedback_source", "feedback_status", "battery_w",
        "battery_age_seconds", "feedback_grid_w", "grid_age_seconds", "next_feedback_at", "meter_w",
        "meter_age_seconds", "import_status", "estimated_load_range_w", "charge_allowance_w", "import_pause_since",
        "solar_surplus_mean_w", "grid_consumer_offset_w", "grid_consumer_pending", "requested_setpoint_w",
        "sell_ct_per_kwh", "reduced_feed_in", "effective_deadband_w", "unconstrained_w", "after_feed_in_w",
        "calculation", "desired_action", "dispatch", "target_setpoint_w",
    ),
    "calculation": ("setting_w", "pv_charge_w", "surplus_w", "grid_consumer_w", "battery_feedback_w", "limits_w",
                    "site_load_w", "meter_fallback_w"),
    "demand": ("mode", "pv_charge", "charge", "discharge", "max_soc", "min_soc", "hysteresis", "has_solar_surplus",
               "recovery_target", "recovery_allowed", "recovery_paused"),
    "latches": ("charge_blocked_by_soc", "discharge_blocked_by_soc", "discharge_solar_only"),
    "command": (
        "role", "command_id", "decision_id", "transition", "state", "cleanup", "refresh", "requested", "effective",
        "limits", "device", "reads", "elapsed_seconds", "deadline", "reason", "sent_at", "observed", "delay_seconds",
        "measured",
    ),
    "limits": ("minimum", "maximum", "deadband", "feed_in", "price_outage_limit"),
    "device": ("minimum", "maximum", "step"),
    "observed": ("state", "value", "received_at"),
    "safety": ("connected", "channels", "guards_clear", "conflicts", "required_unavailable", "mode", "latched",
               "reason", "previous_mode", "conflict", "blocker", "warnings", "cleanup", "last_communication"),
    "warnings": ROLES, "channels": ("hub", "observer"),
    "gap": ("reason", "from_seconds", "to_seconds", "dropped_samples", "dropped_events", "unknown_loss"),
    "marker": (),
    "incident": ("version", "incident_id", "fault", "phase", "requested_before_seconds",
                 "requested_after_seconds", "before_seconds", "cooldown_seconds"),
}
_FIELDS["previous_latches"] = _FIELDS["latches"]
_LABELS = {
    *(key.removeprefix("trigger_") for key in TRIGGERS), "trigger", "repeat", "recovered", "early_stop", "cooldown",
    *CONTROL_MODES, *ROLES, "grid_power", "meter", "external", "none", "ha", "gx", "forecast", "controller",
    "", "%", "W", "kWh", "EUR", "EUR/kWh", "charge", "pv_charge", "discharge", "idle", "blocked",
    "user", "automation", "schedule", "restoration", "integration", "watchdog", "unknown",
    "valid", "stale", "missing", "malformed", "removed", "unavailable", "inactive", "invalid", "disconnected",
    "disabled", "not_detected", "invalid_data", "ready", "incomplete", "waiting", "fallback", "active", "limited",
    "battery_only", "grid_and_battery", "battery_contribution_unknown", "grid_meter_unavailable", "import_limit_reached",
    "soc_unavailable", "awaiting_restoration", "min_soc", "max_soc", "recovery", "gx_minimum_unavailable",
    "battery_soc_unavailable", "awaiting_confirmation", "solar_only", "sell_price_unavailable", "reduced_feed_in",
    "min_grid_setpoint", "max_grid_setpoint", "measured_import", "battery_feedback", "feedback_unavailable",
    "grid_consumer_suppressed", "dispatch_blocked", "pending", "sent", "confirmed", "mismatch", "timeout",
    "failed", "existing", "cancelled", "superseded", "readback", "verify", "suppressed", "recheck_verified",
    "recheck", "recheck_failed", "ownership_check", "restart",
    "Unsupported target, range or device step", "GX authority unavailable", "GX target unavailable",
    "Lost GX session", "GX write failed", "Lost GX session or target", "GX read failed", "Idle target unavailable",
    "Verification pending", "Already matched", "Permanent write cooldown", "Waiting for a fresh RAM ownership check",
    "Waiting for the competing RAM override to become inactive", "Refresh not due",
    "Discharge override unavailable or already owned", "Cannot verify ownership for discharge release",
    "GX setting unavailable", "Unsupported setting", "Waiting for permanent Idle", "Waiting for verified feed-in",
    "RAM target unavailable", "Within deadband", "Waiting for schedule and release evidence",
    "Verification failed", "Verification mismatch", "Verification timeout",
}


def environment(source):
    """Do not substitute the currently installed release for an older recording."""
    version = r"[0-9]+(?:\.[0-9]+){1,3}(?:(?:b|a|rc|\.dev)[0-9]+)?"
    build = source.get("build", {})
    libraries = source.get("libraries", {})
    zone = source.get("time_zone")
    return {
        **filtered_identity(source.get("model"), source.get("firmware")),
        "time_zone": ZoneInfo(zone).key if zone else None,
        "home_assistant": source.get("home_assistant") if re.fullmatch(version, source.get("home_assistant", "")) else None,
        "build": {key: build[key] for key, pattern in (
            ("version", version), ("sha256", "[a-f0-9]{64}"), ("commit", "[a-f0-9]{40}"),
            ("tag", rf"v?{version}(?:-rc\.[0-9]+)?"),
        ) if re.fullmatch(pattern, build.get(key, ""))},
        "libraries": {key: libraries[key] for key in ("victron-mqtt", "paho-mqtt")
                      if re.fullmatch(version, libraries.get(key, ""))},
    }


def _field(key, value):
    if isinstance(value, dict):
        if key == "changes":
            return {
                name: {side: _field(name, change.get(side)) for side in ("old", "new")}
                for name, change in value.items() if name in _SETTINGS_FIELDS
            }
        allowed = _FIELDS.get(key, ())
        return {name: _field(name, item) for name, item in value.items() if name in allowed}
    if isinstance(value, list):
        return [_field(key, item) for item in value]
    if not isinstance(value, str) or value in _LABELS:
        return value
    if key in ("reason", "conflicts", "blocker"):
        return _stop_reason(value)
    if key in ("buy_tariff_ct_per_kwh", "sell_tariff_ct_per_kwh"):
        return _tariff(value)
    if key in ("decision_id", "revision") and re.fullmatch(r"[a-f0-9]{16}-[dr][0-9]+", value):
        return value
    if key in ("command_id", "incident_id") and re.fullmatch(r"[a-f0-9]{32}", value):
        return value
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:.+-]+Z?", value):
        return datetime.fromisoformat(value).isoformat(timespec="microseconds")
    return None


def evidence(row):
    kind = row["kind"]
    if kind not in ("baseline", "sample", "change", "decision", "command", "safety", "settings", "marker", "gap", "incident"):
        raise ValueError
    return {
        "sequence": int(row["sequence"]), "timestamp": datetime.fromisoformat(row["timestamp"]).isoformat(timespec="microseconds"),
        "elapsed_seconds": float(row["elapsed_seconds"]), "kind": kind, "data": _field(kind, row["data"]),
        "local_offset": row["local_offset"] if re.fullmatch(r"[+-][0-9]{2}:[0-9]{2}", row["local_offset"]) else None,
        "context": bool(row.get("context")),
    }
