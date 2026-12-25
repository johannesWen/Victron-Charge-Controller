"""Local GX transport and control."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry


def is_gx_entry(entry: ConfigEntry) -> bool:
    """Identify a direct GX connection by its bound installation."""
    return "installation_id" in entry.data
