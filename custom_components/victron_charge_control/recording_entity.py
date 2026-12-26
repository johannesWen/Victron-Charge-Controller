"""Opt-in recorder diagnostics independent of the GX coordinator."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .const import DOMAIN


class RecordingEntity(Entity):
    """Expose one scalar from the recorder on the controller device."""

    _attr_available = False
    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _attr_should_poll = False

    def __init__(self, entry: ConfigEntry, key: str, field: str) -> None:
        self._field = field
        self._value = None
        self._signal = f"{DOMAIN}_recording_{entry.entry_id}"
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    async def async_added_to_hass(self) -> None:
        """Listen for the initial recovery result and subsequent changes."""
        await super().async_added_to_hass()
        self.async_on_remove(async_dispatcher_connect(self.hass, self._signal, self._update))

    @callback
    def _update(self, metrics: dict) -> None:
        available = metrics["recorder_available"] or self.translation_key == "recording_error"
        value = metrics[self._field] if available else None
        if available != self.available or value != self._value:
            self._attr_available = available
            self._value = value
            self.async_write_ha_state()
