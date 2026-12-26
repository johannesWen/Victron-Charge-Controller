"""Select platform for Victron Charge Control."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONTROL_MODES, DOMAIN, MODE_OFF
from .coordinator import VictronChargeControlCoordinator
from .migration import requires_manual_activation


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up select entities."""
    coordinator: VictronChargeControlCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([ControlModeSelect(coordinator, entry), ActiveFixedPlanSelect(coordinator, entry)])


class ControlModeSelect(CoordinatorEntity[VictronChargeControlCoordinator], SelectEntity, RestoreEntity):
    """Select entity for the control mode (off/auto/manual/force_charge/force_discharge)."""

    _attr_has_entity_name = True
    _attr_translation_key = "control_mode"
    _attr_icon = "mdi:battery-sync"
    _attr_options = CONTROL_MODES

    def __init__(
        self,
        coordinator: VictronChargeControlCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_control_mode"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Victron Charge Control",
            manufacturer="Victron Energy",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def current_option(self) -> str:
        return self.coordinator.control_mode

    async def async_select_option(self, option: str) -> None:
        """Set the control mode."""
        if option not in CONTROL_MODES:
            return
        await self.coordinator.async_set_mode(option, context=self._context)
        self.async_write_ha_state()

    async def async_added_to_hass(self) -> None:
        """Restore last known value on startup."""
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        entry = self.coordinator.config_entry
        if entry.data.get("migration_pending") and not requires_manual_activation(entry):
            # Capture only the v2 state. Subsequent reloads restore effective Off.
            mode = last_state.state if last_state and last_state.state in CONTROL_MODES else MODE_OFF
            self.hass.config_entries.async_update_entry(entry, data={**entry.data, "previous_mode": mode})
        if (
            not requires_manual_activation(entry)
            and not entry.data.get("migration_pending")
            and last_state is not None
            and last_state.state in CONTROL_MODES
            and not self.coordinator.config_entry.runtime_data.control.latched
            and not self.coordinator.config_entry.runtime_data.control.cleanup
        ):
            self.coordinator.control_mode = last_state.state


class ActiveFixedPlanSelect(CoordinatorEntity[VictronChargeControlCoordinator], SelectEntity):
    """Select entity choosing which fixed plan is active (or none).

    Options mirror the defined fixed plans (numbered) plus ``off``. The
    activation itself is persisted in the plan Store, so the select
    entity intentionally does not restore a state on its own — it only
    reflects the coordinator.
    """

    _attr_has_entity_name = True
    _attr_translation_key = "active_fixed_plan"
    _attr_icon = "mdi:calendar-star"

    def __init__(
        self,
        coordinator: VictronChargeControlCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_active_fixed_plan"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Victron Charge Control",
            manufacturer="Victron Energy",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def options(self) -> list[str]:
        return ["off", *(str(plan) for plan in sorted(self.coordinator.fixed_plans))]

    @property
    def current_option(self) -> str:
        active = self.coordinator.active_fixed_plan
        return "off" if active is None else str(active)

    async def async_select_option(self, option: str) -> None:
        """Activate the chosen fixed plan (or none for ``off``)."""
        if option == "off":
            plan: int | None = None
        else:
            try:
                plan = int(option)
            except ValueError:
                return
            if plan not in self.coordinator.fixed_plans:
                return
        self.coordinator.set_active_fixed_plan(plan)
        self.coordinator.record_settings(self._context)
        await self.coordinator.async_request_refresh()
        self.async_write_ha_state()
