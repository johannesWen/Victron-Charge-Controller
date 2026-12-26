"""Dashboard WebSocket commands for forecasts, GX status and diagnostic recordings."""

from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import voluptuous as vol

from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .export_api import instant
from .forecast import ForecastSnapshot
from .recording import LOOKBACK, RecordingError
from .recording_chart import investigate
from .recording_store import SETTINGS, whole_number
from .services import _get_coordinator
from .victron.status import gx_status

RECORDING_COMMAND = f"{DOMAIN}/recording"
MANAGE_COMMAND = f"{DOMAIN}/recording_manage"
CHART_COMMAND = f"{DOMAIN}/recording_chart"
POINT_COMMAND = f"{DOMAIN}/recording_point"
DETAILS_COMMAND = f"{DOMAIN}/recording_details"
COMMAND = "victron_charge_control/solar_forecast"
GX_COMMAND = f"{DOMAIN}/gx_control_status"


@callback
def async_register_commands(hass: HomeAssistant) -> None:
    """Register once by command name, including after config-entry reloads."""
    websocket_api.async_register_command(
        hass, RECORDING_COMMAND, websocket_recording,
        websocket_api.BASE_COMMAND_MESSAGE_SCHEMA.extend({
            "type": RECORDING_COMMAND,
            vol.Optional("action"): vol.In(["status", "configure", "start", "stop", "mark", "save"]),
            vol.Optional("lookback_minutes"): LOOKBACK,
            **SETTINGS,
        }),
    )
    websocket_api.async_register_command(
        hass, MANAGE_COMMAND, websocket_recording,
        websocket_api.BASE_COMMAND_MESSAGE_SCHEMA.extend({
            "type": MANAGE_COMMAND,
            vol.Required("action"): vol.In(["protect", "unprotect", "delete"]),
            vol.Required("session_id"): vol.Match(r"^[0-9a-f]{32}$"),
            vol.Optional("confirm"): bool,
        }),
    )
    websocket_api.async_register_command(
        hass, DETAILS_COMMAND, websocket_recording,
        websocket_api.BASE_COMMAND_MESSAGE_SCHEMA.extend({
            "type": DETAILS_COMMAND,
            vol.Required("session_id"): vol.Match(r"^[0-9a-f]{32}$"),
            vol.Optional("offset", default=0): vol.All(int, vol.Range(min=0, max=2**31 - 1)),
            vol.Optional("limit", default=100): vol.All(int, vol.Range(min=1, max=100)),
        }),
    )
    cursor = {
        vol.Exclusive("at", "cursor"): vol.All(str, instant),
        vol.Exclusive("sequence", "cursor"): vol.All(whole_number, vol.Range(min=0, max=2**31 - 1)),
    }
    for command, extra in ((CHART_COMMAND, {}), (POINT_COMMAND, cursor)):
        websocket_api.async_register_command(
            hass, command, websocket_recording,
            websocket_api.BASE_COMMAND_MESSAGE_SCHEMA.extend({
                "type": command,
                vol.Required("session_id"): vol.Match(r"^[0-9a-f]{32}$"),
                vol.Optional("start"): vol.All(str, instant),
                vol.Optional("end"): vol.All(str, instant),
                **extra,
            }),
        )
    websocket_api.async_register_command(
        hass, COMMAND, websocket_solar_forecast,
        websocket_api.BASE_COMMAND_MESSAGE_SCHEMA.extend({"type": COMMAND}),
    )
    websocket_api.async_register_command(
        hass, GX_COMMAND, websocket_gx_status,
        websocket_api.BASE_COMMAND_MESSAGE_SCHEMA.extend({"type": GX_COMMAND}),
    )


@callback
def websocket_gx_status(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """The aggregate exposes readings even if individual mirrors are disabled."""
    user = connection.user
    if not user or not user.is_active or not (user.is_admin or user.permissions.access_all_entities(POLICY_READ)):
        connection.send_error(msg["id"], websocket_api.ERR_UNAUTHORIZED, "Controller read access required")
        return
    coordinator = _get_coordinator(hass)
    if not coordinator:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Controller is not loaded")
        return
    connection.send_result(msg["id"], gx_status(coordinator.config_entry.runtime_data, admin=user.is_admin))


@callback
def websocket_solar_forecast(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Serialize the cache without refreshing it or exposing source configuration."""
    user = connection.user
    if user is None or not user.is_active:
        connection.send_error(msg["id"], websocket_api.ERR_UNAUTHORIZED, "Authentication required")
        return

    coordinator = _get_coordinator(hass)
    snapshot = (
        coordinator.forecast_coordinator.data if coordinator is not None
        else ForecastSnapshot(status="unavailable", reason="Charge control integration is not loaded")
    )
    if not user.is_admin and not user.permissions.access_all_entities(POLICY_READ):
        # The aggregate contains all sites, so partial entity access is insufficient.
        if not snapshot.discovered_entity_ids or any(
            not user.permissions.check_entity(entity_id, POLICY_READ)
            for entity_id in snapshot.discovered_entity_ids
        ):
            connection.send_error(msg["id"], websocket_api.ERR_UNAUTHORIZED, "Forecast read access required")
            return

    zone = ZoneInfo(hass.config.time_zone)
    today = dt_util.utcnow().astimezone(zone).date()
    bounds = [datetime.combine(today + timedelta(days=i), time.min, zone) for i in range(3)]
    connection.send_result(msg["id"], {
        "status": snapshot.status,
        "usable": snapshot.usable,
        "reason": snapshot.reason,
        "source_updated_at": snapshot.source_updated_at.isoformat() if snapshot.source_updated_at else None,
        "time_zone": hass.config.time_zone,
        "days": [
            {"date": start.date().isoformat(), "start": start.isoformat(), "end": end.isoformat()}
            for start, end in zip(bounds, bounds[1:])
        ],
        "intervals": [
            {
                "start": interval.start.isoformat(), "end": interval.end.isoformat(),
                "pv_estimate": interval.power_kw, "pv_estimate10": interval.lower_power_kw,
            }
            for interval in snapshot.intervals
            if interval.start < bounds[-1] and interval.end > bounds[0]
        ] if snapshot.usable else [],
    })


@websocket_api.async_response
async def websocket_recording(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Use the same entry-owned recording as the Home Assistant actions."""
    user = connection.user
    if not user or not user.is_active or not user.is_admin:
        connection.send_error(msg["id"], websocket_api.ERR_UNAUTHORIZED, "Active administrator required")
        return
    coordinator = _get_coordinator(hass)
    if not coordinator or not (recorder := getattr(coordinator, "recorder", None)):
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Controller is not loaded")
        return
    fields = {k: v for k, v in msg.items() if k not in ("type", "id", "action")}
    action = "details" if msg["type"] == DETAILS_COMMAND else msg.get("action", "status")
    try:
        if msg["type"] in (CHART_COMMAND, POINT_COMMAND):
            result = await investigate(recorder, fields, point=msg["type"] == POINT_COMMAND)
        else:
            result = await recorder.execute(action, fields, card=True)
        if action == "details":
            for row in result["rows"]:
                if row.pop("private_note", None):
                    row["has_note"] = True
    except RecordingError as err:
        connection.send_error(msg["id"], err.code, str(err))
    else:
        connection.send_result(msg["id"], result)
