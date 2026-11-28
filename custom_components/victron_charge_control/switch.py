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

from .const import CONF_PAIR_WINDOW_SECONDS, DOMAIN, MODE_AUTO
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
        key="relative_auto_mode",
        translation_key="relative_auto_mode",
        icon="mdi:chart-bell-curve",
        coordinator_attr="relative_auto_mode",
        default_value=False,
    ),
    VictronCCSwitchDescription(
        key="target_soc_mode",
        translation_key="target_soc_mode",
        icon="mdi:battery-lock",
        coordinator_attr="target_soc_mode",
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
        if self.entity_description.key == "target_soc_mode":
            return self.coordinator.grid_power_entity is not None or self.is_on
        if self.entity_description.key == "battery_power_control_enabled":
            return self.coordinator.battery_power_entity is not None or self.is_on
        if self.entity_description.key == "disable_discharge":
            # Keep turn_off usable even when the actuator or another control fails.
            return self.coordinator.max_discharge_power_entity is not None or self.is_on
        if self.entity_description.key == "grid_consumer_enabled":
            return self.coordinator.grid_consumer_entity is not None
        return super().available

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.key == "target_soc_mode":
            data = self.coordinator.data
            return {
                "source_entity": self.coordinator.grid_power_entity,
                CONF_PAIR_WINDOW_SECONDS: self.coordinator.pair_window_seconds,
                "status": self.coordinator.target_soc_status,
                "reserve_intervention": data.reserve_intervention if data else "none",
                "peak_allowance_w": data.peak_allowance_w if data else None,
                "peak_control_status": data.peak_control_status if data else "disabled",
                "peak_control_reason": data.peak_control_reason if data else None,
                "soc_settings": {
                    key: getattr(self.coordinator, key) for key in self.coordinator.confirmed_soc_settings
                } if self.is_on else None,
            }
        if self.entity_description.key == "battery_power_control_enabled":
            return {
                "source_entity": self.coordinator.battery_power_entity,
                "power_w": self.coordinator.battery_power,
                "feedback_status": self.coordinator.battery_feedback_status,
            }
        if self.entity_description.key == "grid_consumer_enabled":
            return {
                "source_entity": self.coordinator.grid_consumer_entity,
                "power_w": self.coordinator.grid_consumer_power,
                "offset_w": self.coordinator.grid_consumer_offset,
            }
        return None

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable."""
        if (
            self.entity_description.key == "battery_power_control_enabled"
            and self.coordinator.battery_power_entity is None
        ):
            raise ServiceValidationError("Configure a Battery Power sensor first")
        if self.entity_description.key == "grid_consumer_enabled" and not self.available:
            raise ServiceValidationError("Configure a Grid Consumer power sensor first")
        if (
            self.entity_description.key == "disable_discharge"
            and not self.coordinator.max_discharge_power_entity
        ):
            raise ServiceValidationError("Configure a Max discharge power number entity first")
        setattr(self.coordinator, self.entity_description.coordinator_attr, True)
        if self.entity_description.key == "relative_auto_mode" and self.coordinator.control_mode == MODE_AUTO:
            self.coordinator.calculate_auto_schedule()
        await self.coordinator.async_request_refresh()
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable."""
        setattr(self.coordinator, self.entity_description.coordinator_attr, False)
        if self.entity_description.key == "relative_auto_mode" and self.coordinator.control_mode == MODE_AUTO:
            self.coordinator.calculate_auto_schedule()
        await self.coordinator.async_request_refresh()
        self.async_write_ha_state()

    async def async_added_to_hass(self) -> None:
        """Restore last known value on startup."""
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        if last_state is not None and last_state.state in ("on", "off"):
            if self.entity_description.key == "target_soc_mode":
                self.coordinator.restore_target_soc_mode(
                    last_state.state == "on", last_state.attributes.get("soc_settings")
                )
                await self.coordinator.async_request_refresh()
                return
            setattr(
                self.coordinator,
                self.entity_description.coordinator_attr,
                last_state.state == "on" and (
                    self.entity_description.key != "disable_discharge"
                    or self.coordinator.max_discharge_power_entity is not None
                ),
            )
