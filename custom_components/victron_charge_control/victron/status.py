"""Read-only operator status. Never serialize the entry, raw reports or session."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.util import dt as dt_util

from ..const import CONTROL_MODES, MODE_OFF
from .metrics import MISSING, ROLES

if TYPE_CHECKING:
    from .runtime import GXRuntime


def gx_status(runtime: GXRuntime, *, admin: bool = False) -> dict:
    """Share the same filtered evidence across HA actions, WebSocket and diagnostics."""
    control = runtime.control
    now = control.now()
    status = runtime.status
    readings = {
        **(status.readings if status else dict.fromkeys(ROLES, MISSING)),
        "grid_power": status.grid_power if status else MISSING,
    }
    capabilities = {key: reading.state for key, reading in readings.items()}
    ages = {
        key: max(0, now - reading.received_at) if reading.received_at is not None else None
        for key, reading in readings.items()
    }
    measured = {key: readings[key].value for key in ("soc", "grid_power", "battery_power")}
    coordinator = runtime.coordinator
    if coordinator and coordinator.grid_power_entity:
        measured["grid_power"] = coordinator.grid_power
        capabilities["grid_power"] = "valid" if measured["grid_power"] is not None else "unavailable"
        state = runtime.hass.states.get(coordinator.grid_power_entity)
        ages["grid_power"] = (dt_util.utcnow() - state.last_reported).total_seconds() if state else None

    resume = runtime.entry.data.get("previous_mode")
    return {
        "connected": status is not None,
        "channels": runtime.channels,
        "last_communication": runtime.last_communication.isoformat() if runtime.last_communication else None,
        "mode": control.mode,
        "migration_pending": runtime.migration_pending,
        "resume_mode": resume if resume in CONTROL_MODES and resume != MODE_OFF else None,
        "latched": control.latched,
        "stop_id": control.stop_id if admin and control.latched else None,
        "conflict": control.conflict,
        "reason": control.reason,
        "last_watchdog": control.last_watchdog.copy() if control.last_watchdog else None,
        "previous_mode": control.previous_mode,
        "cleanup": list(control.cleanup),
        "blocker": "Complete GX setup in Repairs" if runtime.migration_pending else control.blocker,
        "warnings": control.warnings.copy(),
        "settings": {
            "charge_power": coordinator.charge_power,
            "discharge_power": coordinator.discharge_power,
            "idle": coordinator.idle_setpoint,
            "min_grid_setpoint": coordinator.min_grid_setpoint,
            "max_grid_setpoint": coordinator.max_grid_setpoint,
        } if coordinator else {},
        "commands": {
            key: {
                "requested": cmd.requested,
                "value": cmd.value,
                "state": cmd.state,
                "reason": cmd.reason,
                "reads": cmd.reads,
                "observation": {
                    "value": cmd.observation.value,
                    "state": cmd.observation.state,
                    "age": now - cmd.observation.received_at,
                } if cmd.observation else None,
            }
            for key, cmd in control.commands.latest.items()
        },
        "observed": {
            key: readings[key].value
            for key in ("permanent", "ram", "feed_in", "hold", "dc_pv", "minimum_soc", "active_limit")
        },
        "measured": measured,
        "ages": ages,
        "capabilities": capabilities,
        "missing": [key for key, state in capabilities.items() if state in ("missing", "removed")],
        "required_unavailable": status.blockers if status else [k for k, role in ROLES.items() if role.required],
        "conflicts": list(status.guards.conflicts) if status else [],
    }
