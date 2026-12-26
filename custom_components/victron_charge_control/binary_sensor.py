"""Connection health and recording diagnostics for the native GX controller."""

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import VictronChargeControlCoordinator
from .recording_entity import RecordingEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback,
) -> None:
    """Expose diagnostics on the existing controller device."""
    async_add_entities([
        GXConnection(hass.data[DOMAIN][entry.entry_id], entry),
        RecordingIndicator(entry, "recording_active", "active"),
        RecordingIndicator(entry, "ring_buffer_active", "ring_active"),
        RecordingIndicator(entry, "recording_error", "last_error_code"),
    ])


class RecordingIndicator(RecordingEntity, BinarySensorEntity):
    """An optional recorder status indicator."""

    def __init__(self, entry: ConfigEntry, key: str, field: str) -> None:
        super().__init__(entry, key, field)
        if key == "recording_error":
            self._attr_device_class = BinarySensorDeviceClass.PROBLEM

    @property
    def is_on(self) -> bool:
        return bool(self._value)


class GXConnection(CoordinatorEntity[VictronChargeControlCoordinator], BinarySensorEntity):
    """Both the library and observer must belong to a synchronized session."""

    _attr_has_entity_name = True
    _attr_translation_key = "gx_connection"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, coordinator: VictronChargeControlCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_gx_connection"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    @property
    def available(self) -> bool:
        return True

    @property
    def is_on(self) -> bool:
        return self.coordinator.gx_connected
