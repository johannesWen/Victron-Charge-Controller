"""HA config entry checkpoints and Repairs for the local GX upgrade."""

import asyncio

from homeassistant.config_entries import ConfigEntry, ConfigEntryState, ConfigEntryStore, SAVE_DELAY
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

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


def publish_migration_issue(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Offer the same repair after a cancellation or restart."""
    ir.async_create_issue(
        hass, DOMAIN, f"gx_migration_{entry.entry_id}",
        config_entry_id=entry.entry_id, data={"entry_id": entry.entry_id},
        is_fixable=True, severity=ir.IssueSeverity.WARNING,
        translation_key="gx_migration",
        translation_placeholders={"mode": entry.data.get("previous_mode", MODE_OFF)},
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


def consume_resume(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """A deliberate mode choice replaces the upgrade's one-time offer."""
    if "previous_mode" in entry.data:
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
    except (TimeoutError, OSError):
        pass
    return False


async def async_bind_entry(hass: HomeAssistant, entry: ConfigEntry, data: dict, options: dict) -> bool:
    """Checkpoint the validated wizard summary with effective Off before switching runtime."""
    if not entry.data.get("migration_pending") or entry.state is not ConfigEntryState.LOADED:
        return False
    mapped = {k: v for k, v in data.items() if k not in _OBSOLETE}
    mapped["previous_mode"] = entry.data.get("previous_mode", MODE_OFF)
    checkpoint = {"data": mapped, "options": dict(options)}
    hass.config_entries.async_update_entry(entry, data={**entry.data, "pending_gx": checkpoint})
    if not await _saved(hass, entry, checkpoint):
        return False
    if entry.state is not ConfigEntryState.LOADED or entry.data.get("pending_gx") != checkpoint:
        return False
    hass.config_entries.async_update_entry(entry, data=mapped, options=options)
    hass.config_entries.async_schedule_reload(entry.entry_id)
    return True
