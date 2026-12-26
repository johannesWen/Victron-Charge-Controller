"""Switch platform for Victron Charge Control."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MODE_AUTO
from .coordinator import VictronChargeControlCoordinator


@dataclass(frozen=True, kw_only=True)
class VictronCCSwitchDescription(SwitchEntityDescription):
    """Extended description for Victron CC switch entities."""

    coordinator_attr: str
    default_value: bool = True


SWITCHES: tuple[VictronCCSwitchDescription, ...] = (
    VictronCCSwitchDescription(
        key="charge_allowed",
        translation_key="charge_allowed",
        icon="mdi:battery-plus",
        coordinator_attr="charge_allowed",
        default_value=True,
    ),
    VictronCCSwitchDescription(
        key="discharge_allowed",
        translation_key="discharge_allowed",
        icon="mdi:battery-minus",
        coordinator_attr="discharge_allowed",
        default_value=True,
    ),
    VictronCCSwitchDescription(
        key="grid_feed_in_control_enabled",
        translation_key="grid_feed_in_control_enabled",
        icon="mdi:transmission-tower",
        coordinator_attr="grid_feed_in_control_enabled",
        default_value=False,
    ),
    VictronCCSwitchDescription(
        key="grid_consumer_enabled",
        translation_key="grid_consumer_enabled",
        icon="mdi:power-plug",
        coordinator_attr="grid_consumer_enabled",
        default_value=False,
    ),
    VictronCCSwitchDescription(
        key="control_dc_coupled_feed_in",
        translation_key="control_dc_coupled_feed_in",
        icon="mdi:solar-power-variant",
        coordinator_attr="control_dc_coupled_feed_in",
        default_value=False,
    ),
    VictronCCSwitchDescription(
        key="disable_discharge",
        translation_key="disable_discharge",
        icon="mdi:battery-lock",
        coordinator_attr="disable_discharge",
        default_value=False,
    ),
    VictronCCSwitchDescription(
        key="battery_power_control_enabled",
        translation_key="battery_power_control_enabled",
        icon="mdi:battery-sync",
        coordinator_attr="battery_power_control_enabled",
        default_value=False,
    ),
    VictronCCSwitchDescription(
        key="grid_import_limit_enabled",
        translation_key="grid_import_limit_enabled",
        icon="mdi:transmission-tower-import",
        coordinator_attr="grid_import_limit_enabled",
        default_value=False,
    ),
    VictronCCSwitchDescription(
        key="relative_auto_mode",
        translation_key="relative_auto_mode",
        icon="mdi:chart-bell-curve",
        coordinator_attr="relative_auto_mode",
        default_value=False,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up switch entities."""
    coordinator: VictronChargeControlCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        VictronCCSwitch(coordinator, entry, desc) for desc in SWITCHES
    )


class VictronCCSwitch(CoordinatorEntity[VictronChargeControlCoordinator], SwitchEntity, RestoreEntity):
    """Toggle switch for charge/discharge allowed."""

    _attr_has_entity_name = True
    entity_description: VictronCCSwitchDescription

    def __init__(
        self,
        coordinator: VictronChargeControlCoordinator,
        entry: ConfigEntry,
        description: VictronCCSwitchDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Victron Charge Control",
            manufacturer="Victron Energy",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def is_on(self) -> bool:
        return getattr(self.coordinator, self.entity_description.coordinator_attr)

    @property
    def available(self) -> bool:
        if self.entity_description.key == "grid_import_limit_enabled":
            return self.coordinator.grid_power_configured or self.is_on
        if self.entity_description.key == "battery_power_control_enabled":
            return self.coordinator.battery_power_configured or self.is_on
        if self.entity_description.key == "disable_discharge":
            # Keep turn_off usable even when the actuator or another control fails.
            return self.coordinator.hold_configured or self.is_on
        if self.entity_description.key == "grid_consumer_enabled":
            return self.coordinator.grid_consumer_entity is not None
        return super().available

    def _grid_source(self) -> dict[str, Any]:
        entity = self.coordinator.grid_power_entity
        power = self.coordinator.grid_power
        return {
            **({"grid_source_entity": entity} if entity else {}),
            "grid_source_type": "ha" if entity else "gx" if self.coordinator.grid_power_configured else None,
            "grid_source_configured": self.coordinator.grid_power_configured,
            "grid_source_available": power is not None,
            "grid_power_w": power,
        }

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.key == "grid_import_limit_enabled":
            return {
                **self._grid_source(),
                "estimated_charge_w": self.coordinator.estimated_charge_w,
                "estimated_site_load_range_w": self.coordinator.estimated_site_load_range_w,
                "limit_status": self.coordinator.grid_import_limit_status,
            }
        if self.entity_description.key == "battery_power_control_enabled":
            power = self.coordinator.battery_power
            return {
                "source_type": "gx",
                "source_configured": self.coordinator.battery_power_configured,
                "source_available": power is not None,
                "power_w": power,
                **self._grid_source(),
                "feedback_source": self.coordinator.feedback_source,
                "feedback_status": self.coordinator.battery_feedback_status,
            }
        if self.entity_description.key == "grid_consumer_enabled":
            entity = self.coordinator.grid_consumer_entity
            power = self.coordinator.grid_consumer_power
            return {
                **({"source_entity": entity} if entity else {}),
                "source_type": "ha" if entity else None,
                "source_configured": bool(entity),
                "source_available": power is not None,
                "power_w": power,
                "offset_w": self.coordinator.grid_consumer_offset,
            }
        return None

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable."""
        if self.entity_description.key == "grid_import_limit_enabled" and not self.coordinator.grid_power_configured:
            raise ServiceValidationError("Select a grid power source first")
        if (
            self.entity_description.key == "battery_power_control_enabled"
            and self.coordinator.gx_reading("battery_power").received_at is None
        ):
            raise ServiceValidationError("GX battery power is unavailable")
        if self.entity_description.key == "grid_consumer_enabled" and not self.available:
            raise ServiceValidationError("Configure a Grid Consumer power sensor first")
        if (
            self.entity_description.key == "disable_discharge"
            and not self.coordinator.hold_configured
        ):
            raise ServiceValidationError("GX discharge hold is unavailable")
        await self._async_set_enabled(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable."""
        await self._async_set_enabled(False)

    async def _async_set_enabled(self, enabled: bool) -> None:
        key = self.entity_description.key
        setattr(self.coordinator, self.entity_description.coordinator_attr, enabled)
        self.coordinator.record_settings(self._context)
        if key in ("charge_allowed", "discharge_allowed"):
            # Publish the permission even if the refresh has to wait on a device.
            self.async_write_ha_state()
            await self.coordinator.async_refresh_operator_control(
                cancel_recovery=key == "charge_allowed" and not enabled,
            )
            return
        if key == "relative_auto_mode" and self.coordinator.control_mode == MODE_AUTO:
            self.coordinator.calculate_auto_schedule()
            self.coordinator.record_settings(origin="schedule")
        await self.coordinator.async_request_refresh()
        self.async_write_ha_state()

    async def async_added_to_hass(self) -> None:
        """Restore last known value on startup."""
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        if last_state is not None and last_state.state in ("on", "off"):
            setattr(
                self.coordinator,
                self.entity_description.coordinator_attr,
                last_state.state == "on",
            )
