"""HA config entry checkpoints and Repairs for the local GX upgrade."""

import asyncio
from typing import Literal

from homeassistant.config_entries import ConfigEntry, ConfigEntryState, ConfigEntryStore, SAVE_DELAY
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir

from .victron.client import IdentityError, UnsupportedFirmware, inspect_gx
from .victron.runtime import control_target
from .victron.trust import AuthenticationError
from .const import (
    CONF_AC_GRID_SETPOINT_ENTITY, CONF_BATTERY_POWER_ENTITY, CONF_BATTERY_SOC_ENTITY,
    CONF_DC_COUPLED_PV_FEED_IN_ENTITY, CONF_GRID_SETPOINT_ENTITY, CONF_GX_MINIMUM_SOC_ENTITY,
    CONF_MAX_DISCHARGE_POWER_ENTITY, CONF_MAX_GRID_FEED_IN_ENTITY,
    CONTROL_MODES, DOMAIN, MODE_OFF,
)

_OBSOLETE = {
    CONF_AC_GRID_SETPOINT_ENTITY, CONF_BATTERY_POWER_ENTITY, CONF_BATTERY_SOC_ENTITY,
    CONF_DC_COUPLED_PV_FEED_IN_ENTITY, CONF_GRID_SETPOINT_ENTITY, CONF_GX_MINIMUM_SOC_ENTITY,
    CONF_MAX_DISCHARGE_POWER_ENTITY, CONF_MAX_GRID_FEED_IN_ENTITY,
    "migration_pending", "pending_gx",
}


def requires_manual_activation(entry: ConfigEntry) -> bool:
    """Even a declined resume (previous mode Off) still requires a direct user choice."""
    return "previous_mode" in entry.data


def publish_migration_issue(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Offer the same repair after a cancellation or restart."""
    ir.async_create_issue(
        hass, DOMAIN, f"gx_migration_{entry.entry_id}",
        config_entry_id=entry.entry_id, data={"entry_id": entry.entry_id},
        is_fixable=True, severity=ir.IssueSeverity.WARNING,
        translation_key="gx_migration",
        translation_placeholders={
            "mode": entry.data.get("previous_mode", MODE_OFF),
            "entity": hass.data[DOMAIN][entry.entry_id].legacy_release_entity or "—",
        },
    )


def offer_resume(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Only migration may offer a saved mode. Safety stops have a separate release."""
    ir.async_delete_issue(hass, DOMAIN, f"gx_migration_{entry.entry_id}")
    mode = entry.data.get("previous_mode")
    if mode in CONTROL_MODES and mode != MODE_OFF:
        ir.async_create_issue(
            hass, DOMAIN, f"gx_resume_{entry.entry_id}",
            config_entry_id=entry.entry_id, data={"entry_id": entry.entry_id},
            is_fixable=True, severity=ir.IssueSeverity.WARNING,
            translation_key="gx_resume", translation_placeholders={"mode": mode},
        )
    else:
        ir.async_delete_issue(hass, DOMAIN, f"gx_resume_{entry.entry_id}")


def consume_resume(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """A deliberate mode choice replaces the upgrade's one-time offer."""
    if requires_manual_activation(entry):
        data = dict(entry.data)
        del data["previous_mode"]
        hass.config_entries.async_update_entry(entry, data=data)
        ir.async_delete_issue(hass, DOMAIN, f"gx_resume_{entry.entry_id}")


async def _saved(hass: HomeAssistant, entry: ConfigEntry, checkpoint: dict) -> bool:
    """HA delays entry writes. Verify its saved copy before retiring old references."""
    try:
        async with asyncio.timeout(SAVE_DELAY + 3):
            await asyncio.sleep(SAVE_DELAY)
            while entry.data.get("pending_gx") == checkpoint:
                saved = await ConfigEntryStore(hass).async_load()
                if saved and any(
                    row["entry_id"] == entry.entry_id and row["data"].get("pending_gx") == checkpoint
                    for row in saved["entries"]
                ):
                    return True
                await asyncio.sleep(0.2)
    except (OSError, HomeAssistantError):
        pass
    return False


def _ready(hass, entry, coordinator) -> bool:
    return (
        entry.state is ConfigEntryState.LOADED and entry.data.get("migration_pending")
        and hass.state not in (CoreState.stopping, CoreState.final_write, CoreState.stopped)
        and coordinator is not None and hass.data[DOMAIN].get(entry.entry_id) is coordinator
        and coordinator.schedule_ready
    )


def _finish(hass, entry, coordinator, checkpoint: dict) -> bool:
    """Only retire the old configuration after a durable matching checkpoint."""
    if (
        not _ready(hass, entry, coordinator) or entry.data.get("pending_gx") != checkpoint
        or coordinator.legacy_release_entity
        or coordinator.migration_hold not in (None, control_target(checkpoint["data"]))
    ):
        return False
    hass.config_entries.async_update_entry(entry, **checkpoint)
    hass.config_entries.async_schedule_reload(entry.entry_id)
    return True


async def async_bind_entry(hass: HomeAssistant, entry: ConfigEntry, data: dict, options: dict) -> bool:
    """Checkpoint the validated wizard summary with effective Off before switching runtime."""
    coordinator = hass.data[DOMAIN].get(entry.entry_id)
    if not _ready(hass, entry, coordinator) or coordinator.migration_hold not in (None, control_target(data)):
        return False
    mapped = {k: v for k, v in data.items() if k not in _OBSOLETE}
    mapped["previous_mode"] = entry.data.get("previous_mode", MODE_OFF)
    checkpoint = {"data": mapped, "options": dict(options)}
    hass.config_entries.async_update_entry(entry, data={**entry.data, "pending_gx": checkpoint})
    if not await _saved(hass, entry, checkpoint) or entry.data.get("pending_gx") != checkpoint:
        return False
    if coordinator.legacy_release_entity:
        publish_migration_issue(hass, entry)
        return True
    return _finish(hass, entry, coordinator, checkpoint)


async def async_review(
    hass, entry, checkpoint: dict, entity_id: str, *, owned: bool,
) -> Literal["setup_required", "verification_failed"] | None:
    """Match the user's evidence to a fresh read before adopting any RAM hold."""
    from .config_flow import valid_input_sources

    coordinator = hass.data[DOMAIN].get(entry.entry_id)
    if not _ready(hass, entry, coordinator) or not await _saved(hass, entry, checkpoint):
        return "verification_failed"
    data = checkpoint["data"]
    try:
        identity, reports = await inspect_gx(data)
    except (IdentityError, UnsupportedFirmware, AuthenticationError, OSError):
        return "verification_failed"
    status = reports.status(data["binding"])
    if (
        not _ready(hass, entry, coordinator) or entry.data.get("pending_gx") != checkpoint
        or identity.installation_id != data["installation_id"]
    ):
        return "verification_failed"
    if status.binding_errors(data["binding"]) or not valid_input_sources(hass, data):
        return "setup_required"
    if owned and status.readings["hold"].value != 0:
        return "verification_failed"
    if not await coordinator.async_resolve_legacy(entity_id, target=control_target(data) if owned else None):
        return "verification_failed"
    return None if _finish(hass, entry, coordinator, checkpoint) else "verification_failed"
