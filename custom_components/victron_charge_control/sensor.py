"""Sensor platform for Victron Charge Control."""

from __future__ import annotations

from datetime import datetime, timedelta
from hashlib import sha256
from math import isfinite

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorExtraStoredData,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory, PERCENTAGE, UnitOfEnergy, UnitOfInformation, UnitOfPower, UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .coordinator import ChargeControlData, VictronChargeControlCoordinator
from .forecast import SolcastForecastCoordinator
from .epex import normalize_price_eur_per_kwh, parse_epex_start_time
from .recording_entity import RecordingEntity
from .schedule import active_slot
from .victron.metrics import Reading

_GX_SENSORS = {
    "soc": "battery_soc",
    "battery_power": "battery_power",
    "grid_power": "grid_power",
    "minimum_soc": "configured_minimum_soc",
    "active_limit": "active_soc_limit",
    "permanent": "observed_permanent_setpoint",
    "ram": "observed_ram_setpoint",
    "feed_in": "observed_maximum_feed_in",
    "hold": "observed_discharge_hold",
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up sensor entities."""
    coordinator: VictronChargeControlCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            *(GXObservationSensor(coordinator, entry, role) for role in _GX_SENSORS),
            LastGXCommunicationSensor(coordinator, entry),
            RecordingSensor(entry, "recording_remaining", "remaining_seconds"),
            RecordingSensor(entry, "recordings_count", "recording_count"),
            RecordingSensor(entry, "recording_storage_used", "storage_bytes"),
            RecordingSensor(entry, "last_recording", "last_recording"),
            RecordingSensor(entry, "dropped_samples", "dropped_samples"),
            DesiredActionSensor(coordinator, entry),
            TargetSetpointSensor(coordinator, entry),
            CurrentPriceSensor(coordinator, entry),
            ScheduleSensor(coordinator, entry, "charge"),
            ScheduleSensor(coordinator, entry, "discharge"),
            ScheduleSensor(coordinator, entry, "pv_charge"),
            ScheduleSensor(coordinator, entry, "blocked_charging"),
            ScheduleSensor(coordinator, entry, "blocked_discharging"),
            ChargePlanSensor(coordinator, entry),
            FixedPlansSensor(coordinator, entry),
            LastScheduleUpdateSensor(coordinator, entry),
            GridFeedInStatusSensor(coordinator, entry),
            GridEnergyCostSensor(coordinator, entry, "grid_cost"),
            GridEnergyCostSensor(coordinator, entry, "grid_revenue"),
            GridEnergySensor(coordinator, entry, "grid_import"),
            GridEnergySensor(coordinator, entry, "grid_export"),
            SolarSurplusMeanSensor(coordinator, entry),
            SolarSurplusStatusSensor(coordinator, entry),
            SolarForecastStatusSensor(coordinator.forecast_coordinator, entry),
            SolarForecastLastUpdatedSensor(coordinator.forecast_coordinator, entry),
            SolarForecastCoverageSensor(coordinator.forecast_coordinator, entry),
        ]
    )


class RecordingSensor(RecordingEntity, SensorEntity):
    """An optional recorder metric."""

    def __init__(self, entry: ConfigEntry, key: str, field: str) -> None:
        super().__init__(entry, key, field)
        if key == "recording_remaining":
            self._attr_device_class = SensorDeviceClass.DURATION
            self._attr_native_unit_of_measurement = UnitOfTime.SECONDS
        elif key == "recording_storage_used":
            self._attr_device_class = SensorDeviceClass.DATA_SIZE
            self._attr_native_unit_of_measurement = UnitOfInformation.MEGABYTES
        elif key == "last_recording":
            self._attr_device_class = SensorDeviceClass.TIMESTAMP

    @property
    def native_value(self) -> int | float | datetime | None:
        if self._value is None:
            return None
        if self.translation_key == "recording_storage_used":
            return self._value / 1_000_000
        if self.translation_key == "last_recording":
            return datetime.fromisoformat(self._value)
        return self._value


class VictronCCBaseSensor(CoordinatorEntity[VictronChargeControlCoordinator], SensorEntity):
    """Base class for Victron CC sensors."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: VictronChargeControlCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Victron Charge Control",
            manufacturer="Victron Energy",
            entry_type=DeviceEntryType.SERVICE,
        )


class GXObservationSensor(VictronCCBaseSensor):
    """Expose the current observation independently of control or tariff health."""

    def __init__(
        self, coordinator: VictronChargeControlCoordinator, entry: ConfigEntry, role: str,
    ) -> None:
        super().__init__(coordinator, entry)
        self._role = role
        self._attr_translation_key = _GX_SENSORS[role]
        self._attr_unique_id = f"{entry.entry_id}_{self._attr_translation_key}"
        if role in ("soc", "battery_power", "grid_power"):
            self._attr_state_class = SensorStateClass.MEASUREMENT
        else:
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
        if role in ("feed_in", "hold"):
            self._attr_entity_registry_enabled_default = False
        if role in ("soc", "minimum_soc", "active_limit"):
            self._attr_device_class = SensorDeviceClass.BATTERY
            self._attr_native_unit_of_measurement = PERCENTAGE
        else:
            self._attr_device_class = SensorDeviceClass.POWER
            self._attr_native_unit_of_measurement = UnitOfPower.WATT

    @property
    def _reading(self) -> Reading:
        return self.coordinator.gx_reading(self._role)

    @property
    def available(self) -> bool:
        if self._role == "grid_power":
            return self.coordinator.grid_power is not None
        return self._reading.state in ("valid", "inactive")

    @property
    def native_value(self) -> float | None:
        if self._role == "grid_power":
            return self.coordinator.grid_power
        return self._reading.value

    @property
    def extra_state_attributes(self) -> dict[str, str] | None:
        if self._role in ("ram", "permanent", "hold", "feed_in"):
            return {"observation_state": self._reading.state}
        return None


class LastGXCommunicationSensor(VictronCCBaseSensor):
    """Keep the last successful report visible through connection loss."""

    _attr_translation_key = "last_gx_communication"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: VictronChargeControlCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_last_gx_communication"

    @property
    def available(self) -> bool:
        return self.native_value is not None

    @property
    def native_value(self) -> datetime | None:
        return self.coordinator.last_gx_communication


class SolarForecastBaseSensor(CoordinatorEntity[SolcastForecastCoordinator], SensorEntity):
    """Expose forecast diagnostics independently of battery control health."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: SolcastForecastCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_{self._attr_translation_key}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    @property
    def available(self) -> bool:
        return True


class SolarForecastStatusSensor(SolarForecastBaseSensor):
    """Expose forecast status and a small source inventory."""

    _attr_translation_key = "solar_forecast_status"
    _attr_icon = "mdi:solar-power"

    @property
    def native_value(self) -> str:
        return self.coordinator.data.status

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        data = self.coordinator.data
        return {
            "source_entry_id": data.source_entry_id,
            "discovered_entity_ids": data.discovered_entity_ids,
            "coverage_start": data.coverage_start,
            "coverage_end": data.coverage_end,
            "reason": data.reason,
        }


class SolarForecastLastUpdatedSensor(SolarForecastBaseSensor):
    """Expose Solcast's source timestamp, including when its forecast is unusable."""

    _attr_translation_key = "solar_forecast_last_updated"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:clock-check-outline"

    @property
    def native_value(self) -> datetime | None:
        return self.coordinator.data.source_updated_at


class SolarForecastCoverageSensor(SolarForecastBaseSensor):
    """Expose continuous forecast coverage from now in hours."""

    _attr_translation_key = "solar_forecast_coverage"
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.HOURS
    _attr_suggested_display_precision = 1
    _attr_icon = "mdi:timeline-clock-outline"

    @property
    def native_value(self) -> float:
        return self.coordinator.data.coverage_hours


class VictronCCBaseRestoreSensor(
    CoordinatorEntity[VictronChargeControlCoordinator],
    RestoreSensor,
):
    """Base class for Victron CC sensors that restore state."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: VictronChargeControlCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Victron Charge Control",
            manufacturer="Victron Energy",
            entry_type=DeviceEntryType.SERVICE,
        )

        # Bind to this runtime's counters. A report during reconfiguration
        # can arrive after HA updates entry.data and before unloading us.
        meter = entry.data.get("binding", {}).get("meter")
        native = None
        if meter not in (None, "none"):
            identity = f"{entry.data.get('installation_id')}:{meter}"
            native = sha256(identity.encode()).hexdigest()
        self._meter_sources = {
            "import": coordinator.grid_consumption_entity or native,
            "export": coordinator.grid_feed_in_energy_entity or native,
        }
        self._restored_total: float | None = None

    @property
    def extra_restore_state_data(self) -> SensorExtraStoredData:
        """Keep totals through reloads with both optional meters deselected."""
        if self.native_value is None:
            return SensorExtraStoredData(self._restored_total, self.native_unit_of_measurement)
        return super().extra_restore_state_data

    def _restore_baselines(self, attributes) -> tuple[float | None, float | None]:
        sources = self._meter_sources
        # The old source_entities list cannot distinguish a lone import from
        # a lone export. Use the original mapping saved by the migration flow.
        legacy = self.coordinator.config_entry.data.get("legacy_meters", sources)
        previous = attributes.get("meter_sources", legacy)
        if not isinstance(previous, dict):
            return None, None
        return (
            self._as_float(attributes.get("last_grid_consumption_kwh"))
            if sources["import"] and sources["import"] == previous.get("import") else None,
            self._as_float(attributes.get("last_grid_feed_in_kwh"))
            if sources["export"] and sources["export"] == previous.get("export") else None,
        )

    @staticmethod
    def _as_float(value: object) -> float | None:
        try:
            parsed = float(value)
        except (TypeError, ValueError, OverflowError):
            return None
        return parsed if isfinite(parsed) else None

    @staticmethod
    def _as_datetime(value: object) -> datetime | None:
        if isinstance(value, datetime):
            return value
        if isinstance(value, str):
            return dt_util.parse_datetime(value)
        return None


class GridEnergyCostSensor(VictronCCBaseRestoreSensor):
    """Sensor showing cumulative gross cost/revenue from optional kWh meters."""

    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_state_class = SensorStateClass.TOTAL
    _attr_native_unit_of_measurement = "EUR"
    _attr_suggested_display_precision = 2
    _attr_icon = "mdi:currency-eur"

    def __init__(
        self,
        coordinator: VictronChargeControlCoordinator,
        entry: ConfigEntry,
        tracker: str,
    ) -> None:
        super().__init__(coordinator, entry)
        self._tracker = tracker
        self._attr_translation_key = {
            "grid_cost": "grid_energy_cost",
            "grid_revenue": "grid_energy_revenue",
        }[tracker]
        self._attr_unique_id = f"{entry.entry_id}_{self._attr_translation_key}"

    @property
    def _source_entities(self) -> list[str]:
        return [
            entity_id
            for entity_id in (
                self.coordinator.grid_consumption_entity,
                self.coordinator.grid_feed_in_energy_entity,
            )
            if entity_id is not None
        ]

    @property
    def _coordinator_value(self) -> float | None:
        if self._tracker == "grid_cost":
            return self.coordinator.grid_energy_cost
        return self.coordinator.grid_energy_revenue

    @property
    def available(self) -> bool:
        return (self.coordinator.import_configured or self.coordinator.export_configured) and super().available

    async def async_added_to_hass(self) -> None:
        """Restore cumulative EUR value and last kWh baseline."""
        await super().async_added_to_hass()
        await self._restore_cost_state()

    async def _restore_cost_state(self) -> None:
        """Restore cumulative EUR value and meter baseline from HA storage."""
        total = None
        last_sensor_data = await self.async_get_last_sensor_data()
        if last_sensor_data is not None:
            total = self._as_float(last_sensor_data.native_value)

        last_state = await self.async_get_last_state()
        last_grid_consumption_kwh = None
        last_grid_feed_in_kwh = None
        last_cost_update = None
        if last_state is not None:
            if total is None:
                total = self._as_float(last_state.state)
            last_grid_consumption_kwh, last_grid_feed_in_kwh = self._restore_baselines(last_state.attributes)
            last_cost_update = self._as_datetime(
                last_state.attributes.get("last_cost_update")
            )

        self._restored_total = total
        self.coordinator.restore_cost_state(
            self._tracker,
            total,
            last_cost_update,
            last_grid_consumption_kwh,
            last_grid_feed_in_kwh,
        )

    def _build_attributes(self) -> dict[str, object]:
        data: ChargeControlData | None = self.coordinator.data
        last_cost_update = self.coordinator.last_cost_update
        return {
            "source_entities": self._source_entities,
            "meter_sources": self._meter_sources,
            "last_grid_consumption_kwh": self.coordinator.last_grid_consumption_kwh,
            "last_grid_feed_in_kwh": self.coordinator.last_grid_feed_in_kwh,
            "last_cost_update": (
                last_cost_update.isoformat() if last_cost_update else None
            ),
            "current_price_eur_per_kwh": (
                data.current_price_eur_per_kwh if data else None
            ),
            "export_price_eur_per_kwh": data.export_price_eur_per_kwh if data else None,
        }

    @callback
    def _handle_coordinator_update(self) -> None:
        self._attr_native_value = self.native_value
        self._attr_extra_state_attributes = self._build_attributes()
        self.async_write_ha_state()

    @property
    def native_value(self) -> float | None:
        return self._coordinator_value

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        return self._build_attributes()


class GridEnergySensor(VictronCCBaseRestoreSensor):
    """Sensor showing cumulative energy import/export in kWh."""

    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_suggested_display_precision = 2
    _attr_icon = "mdi:transmission-tower"

    def __init__(
        self,
        coordinator: VictronChargeControlCoordinator,
        entry: ConfigEntry,
        tracker: str,
    ) -> None:
        super().__init__(coordinator, entry)
        self._tracker = tracker
        self._attr_translation_key = {
            "grid_import": "grid_energy_import",
            "grid_export": "grid_energy_export",
        }[tracker]
        self._attr_unique_id = f"{entry.entry_id}_{self._attr_translation_key}"

    @property
    def _coordinator_value(self) -> float | None:
        if self._tracker == "grid_import":
            return self.coordinator.grid_energy_import
        return self.coordinator.grid_energy_export

    @property
    def available(self) -> bool:
        return (self.coordinator.import_configured or self.coordinator.export_configured) and super().available

    @property
    def _source_entities(self) -> list[str]:
        return [
            entity_id
            for entity_id in (
                self.coordinator.grid_consumption_entity,
                self.coordinator.grid_feed_in_energy_entity,
            )
            if entity_id is not None
        ]

    async def async_added_to_hass(self) -> None:
        """Restore cumulative kWh value and baseline."""
        await super().async_added_to_hass()
        await self._restore_energy_state()

    async def _restore_energy_state(self) -> None:
        """Restore cumulative kWh value and meter baseline from HA storage."""
        total = None
        last_sensor_data = await self.async_get_last_sensor_data()
        if last_sensor_data is not None:
            total = self._as_float(last_sensor_data.native_value)

        last_state = await self.async_get_last_state()
        last_grid_consumption_kwh = None
        last_grid_feed_in_kwh = None
        last_energy_update = None
        if last_state is not None:
            if total is None:
                total = self._as_float(last_state.state)
            last_grid_consumption_kwh, last_grid_feed_in_kwh = self._restore_baselines(last_state.attributes)
            last_energy_update = self._as_datetime(
                last_state.attributes.get("last_energy_update")
            )

        self._restored_total = total
        self.coordinator.restore_energy_state(
            self._tracker,
            total,
            last_energy_update,
            last_grid_consumption_kwh,
            last_grid_feed_in_kwh,
        )

    def _build_attributes(self) -> dict[str, object]:
        data: ChargeControlData | None = self.coordinator.data
        last_energy_update = self.coordinator.last_energy_update
        return {
            "source_entities": self._source_entities,
            "meter_sources": self._meter_sources,
            "last_grid_consumption_kwh": self.coordinator.last_grid_consumption_kwh,
            "last_grid_feed_in_kwh": self.coordinator.last_grid_feed_in_kwh,
            "last_energy_update": (
                last_energy_update.isoformat() if last_energy_update else None
            ),
        }

    @callback
    def _handle_coordinator_update(self) -> None:
        self._attr_native_value = self.native_value
        self._attr_extra_state_attributes = self._build_attributes()
        self.async_write_ha_state()

    @property
    def native_value(self) -> float | None:
        return self._coordinator_value

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        return self._build_attributes()


class DesiredActionSensor(VictronCCBaseSensor):
    """Sensor showing the current desired action (charge/discharge/idle)."""

    _attr_translation_key = "desired_action"
    _attr_icon = "mdi:battery-sync"

    def __init__(
        self,
        coordinator: VictronChargeControlCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_desired_action"

    @callback
    def _handle_coordinator_update(self) -> None:
        data: ChargeControlData | None = self.coordinator.data
        if data is None:
            self._attr_native_value = "idle"
        else:
            self._attr_native_value = data.desired_action
            self._attr_icon = {
                "charge": "mdi:battery-charging",
                "pv_charge": "mdi:solar-power-variant",
                "discharge": "mdi:battery-arrow-down",
            }.get(data.desired_action, "mdi:battery-outline")
        self._attr_extra_state_attributes = {
            "mode": self.coordinator.control_mode,
            "soc_recovery_target": data.soc_recovery_target if data else None,
            "soc_recovery_pause_reason": data.soc_recovery_pause_reason if data else None,
            "soc_recovery_paused_by_max_soc": data.soc_recovery_paused_by_max_soc if data else False,
            "charge_hours": self.coordinator.data.charge_hours if self.coordinator.data else [],
            "discharge_hours": self.coordinator.data.discharge_hours if self.coordinator.data else [],
            "pv_charge_hours": self.coordinator.data.pv_charge_hours if self.coordinator.data else [],
            "blocked_charging_hours": self.coordinator.blocked_charging_hours,
            "blocked_discharging_hours": self.coordinator.blocked_discharging_hours,
        }
        self.async_write_ha_state()

    @property
    def native_value(self) -> str:
        data = self.coordinator.data
        return data.desired_action if data else "idle"


class TargetSetpointSensor(VictronCCBaseSensor):
    """Sensor showing the target grid setpoint in Watts."""

    _attr_translation_key = "target_setpoint"
    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_icon = "mdi:flash"

    def __init__(
        self,
        coordinator: VictronChargeControlCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_target_setpoint"

    @callback
    def _handle_coordinator_update(self) -> None:
        data: ChargeControlData | None = self.coordinator.data
        if data is None:
            self._attr_native_value = 0.0
        else:
            self._attr_native_value = data.target_setpoint
        self.async_write_ha_state()

    @property
    def native_value(self) -> float:
        data = self.coordinator.data
        return data.target_setpoint if data else 0.0

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data
        return {"calculation": data.setpoint_calculation if data else None}


class CurrentPriceSensor(VictronCCBaseSensor):
    """Sensor showing the current EPEX spot price."""

    _attr_translation_key = "current_price"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "€/kWh"
    _attr_icon = "mdi:currency-eur"

    def __init__(
        self,
        coordinator: VictronChargeControlCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_current_price"

    @callback
    def _handle_coordinator_update(self) -> None:
        data: ChargeControlData | None = self.coordinator.data
        if data is None:
            self._attr_extra_state_attributes = {}
        else:
            self._attr_extra_state_attributes = {
                **{
                    key: value for key, value in data.epex_attributes.items()
                    if key not in ("device_class", "state_class", "unit_of_measurement")
                },
                "import_price_eur_per_kwh": data.current_price_eur_per_kwh,
                "export_price_eur_per_kwh": data.export_price_eur_per_kwh,
            }
        self.async_write_ha_state()

    @property
    def native_value(self) -> float | None:
        data = self.coordinator.data
        if data is None:
            return None
        return normalize_price_eur_per_kwh(data.current_price, data.epex_attributes)


class ScheduleSensor(VictronCCBaseSensor):
    """Sensor showing scheduled charge or discharge hours as a comma-separated string."""

    _attr_icon = "mdi:clock-outline"
    _unrecorded_attributes = frozenset({"slots"})

    def __init__(
        self,
        coordinator: VictronChargeControlCoordinator,
        entry: ConfigEntry,
        schedule_type: str,
    ) -> None:
        super().__init__(coordinator, entry)
        self._schedule_type = schedule_type
        self._attr_unique_id = f"{entry.entry_id}_{schedule_type}_hours"
        self._attr_translation_key = f"{schedule_type}_hours"
        self._attr_icon = {
            "charge": "mdi:battery-charging",
            "pv_charge": "mdi:solar-power-variant",
            "discharge": "mdi:battery-arrow-down",
            "blocked_charging": "mdi:cancel",
            "blocked_discharging": "mdi:cancel",
        }.get(schedule_type, "mdi:clock-outline")

    @staticmethod
    def _format_slots(slots: list[dict]) -> str:
        """Keep the legacy hourly text when it fits HA's state length limit."""
        grouped = {}
        duration = 0.0
        for slot in slots:
            start = parse_epex_start_time(slot.get("start_time"))
            end = parse_epex_start_time(slot.get("end_time"))
            hours = (end - start).total_seconds() / 3600 if start and end else 1
            duration += hours
            label = str(slot["hour"]) if hours == 1 and not slot.get("minute", 0) else f"{slot['hour']:02}:{slot.get('minute', 0):02}"
            grouped.setdefault(slot["date"], []).append(label)
        text = "|".join(f"{date}:{','.join(labels)}" for date, labels in sorted(grouped.items()))
        return text if len(text) <= 255 else f"{duration:g} h scheduled"

    @property
    def extra_state_attributes(self) -> dict:
        data = self.coordinator.data
        if data is None or self._schedule_type not in ("charge", "discharge", "pv_charge"):
            return {}
        return {"slots": getattr(data, f"{self._schedule_type}_hours"),
                "time_zone": self.coordinator.hass.config.time_zone}

    @callback
    def _handle_coordinator_update(self) -> None:
        data: ChargeControlData | None = self.coordinator.data
        if data is None:
            self._attr_native_value = ""
        else:
            if self._schedule_type in ("charge", "discharge", "pv_charge"):
                slots = {
                    "charge": data.charge_hours,
                    "discharge": data.discharge_hours,
                    "pv_charge": data.pv_charge_hours,
                }.get(self._schedule_type, [])
                self._attr_native_value = self._format_slots(slots)
            else:
                hours = {
                    "blocked_charging": data.blocked_charging_hours,
                    "blocked_discharging": data.blocked_discharging_hours,
                }.get(self._schedule_type, [])
                self._attr_native_value = ",".join(str(h) for h in hours)
        self.async_write_ha_state()

    @property
    def native_value(self) -> str:
        data = self.coordinator.data
        if data is None:
            return ""
        if self._schedule_type in ("charge", "discharge", "pv_charge"):
            slots = {
                "charge": data.charge_hours,
                "discharge": data.discharge_hours,
                "pv_charge": data.pv_charge_hours,
            }.get(self._schedule_type, [])
            return self._format_slots(slots)
        hours = {
            "blocked_charging": data.blocked_charging_hours,
            "blocked_discharging": data.blocked_discharging_hours,
        }.get(self._schedule_type, [])
        return ",".join(str(h) for h in hours)


class ChargePlanSensor(VictronCCBaseSensor):
    """Sensor showing the full charge/discharge plan based on EPEX prices."""

    _attr_translation_key = "charge_plan"
    _attr_icon = "mdi:calendar-clock"
    _unrecorded_attributes = frozenset({"plan", "charge_hours", "discharge_hours", "pv_charge_hours"})

    def __init__(
        self,
        coordinator: VictronChargeControlCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_charge_plan"

    def _build_plan(self, data: ChargeControlData) -> list[dict]:
        """Apply schedule coverage to the complete, normalized price timeline."""
        schedules = {
            action: [(parse_epex_start_time(slot["start_time"]), parse_epex_start_time(slot["end_time"]))
                     for slot in slots]
            for action, slots in (("pv_charge", data.pv_charge_hours),
                                  ("charge", data.charge_hours),
                                  ("discharge", data.discharge_hours))
        }
        plan = []
        for period in data.prices_today + data.prices_tomorrow:
            start = parse_epex_start_time(period["start_time"])
            hour = period["hour"]
            action = next((action for action, slots in schedules.items() if active_slot(slots, start)), None)
            if action is None:
                charging = hour in data.blocked_charging_hours
                discharging = hour in data.blocked_discharging_hours
                action = ("blocked" if charging and discharging else "blocked_charging" if charging
                          else "blocked_discharging" if discharging else "idle")
            entry = {**period, "action": action}
            if action == "discharge" and "export_price" in period:
                entry["price"] = period["export_price"]
            elif action == "charge" and "import_price" in period:
                entry["price"] = period["import_price"]
            plan.append(entry)
        return plan

    @callback
    def _handle_coordinator_update(self) -> None:
        data: ChargeControlData | None = self.coordinator.data
        if data is None:
            self._attr_native_value = "unknown"
            self._attr_extra_state_attributes = {
                "plan": [], "time_zone": self.coordinator.hass.config.time_zone,
                "price_reference_min": None, "price_reference_max": None,
            }
        else:
            self._attr_native_value = self._plan_summary(data)
            self._attr_extra_state_attributes = {
                "plan": self._build_plan(data),
                "price_formula_configured": self.coordinator.price_formula_configured,
                "time_zone": self.coordinator.hass.config.time_zone,
                "price_reference_min": data.price_reference_min,
                "price_reference_max": data.price_reference_max,
                "charge_hours": data.charge_hours,
                "discharge_hours": data.discharge_hours,
                "pv_charge_hours": data.pv_charge_hours,
                "blocked_charging_hours": data.blocked_charging_hours,
                "blocked_discharging_hours": data.blocked_discharging_hours,
            }
        self.async_write_ha_state()

    @staticmethod
    def _plan_summary(data: ChargeControlData) -> str:
        parts = [f"{len(data.charge_hours)} charge", f"{len(data.discharge_hours)} discharge"]
        if data.pv_charge_hours:
            parts.append(f"{len(data.pv_charge_hours)} pv_charge")
        return ", ".join(parts)

    @property
    def native_value(self) -> str:
        data = self.coordinator.data
        if data is None:
            return "unknown"
        return self._plan_summary(data)


class FixedPlansSensor(VictronCCBaseSensor):
    """Sensor exposing the defined fixed plans and which one is active.

    State is the number of defined plans; the ``plans`` attribute holds
    each plan's recurring hour-of-day lists (the card's data source for
    the fixed-plan editor) and ``active`` the activated plan number.
    """

    _attr_translation_key = "fixed_plans"
    _attr_icon = "mdi:calendar-multiple"

    def __init__(
        self,
        coordinator: VictronChargeControlCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_fixed_plans"

    @staticmethod
    def _plan_attributes(data: ChargeControlData) -> dict:
        return {
            "plans": {str(plan): plan_data for plan, plan_data in sorted(data.fixed_plans.items())},
            "active": data.active_fixed_plan,
        }

    @callback
    def _handle_coordinator_update(self) -> None:
        data: ChargeControlData | None = self.coordinator.data
        if data is None:
            self._attr_native_value = "unknown"
        else:
            self._attr_native_value = len(data.fixed_plans)
        self.async_write_ha_state()

    @property
    def native_value(self) -> str | int:
        data = self.coordinator.data
        if data is None:
            return "unknown"
        return len(data.fixed_plans)

    @property
    def extra_state_attributes(self) -> dict:
        data = self.coordinator.data
        if data is None:
            return {"plans": {}, "active": None}
        return self._plan_attributes(data)


class LastScheduleUpdateSensor(VictronCCBaseSensor):
    """Sensor showing the timestamp of the last schedule update."""

    _attr_translation_key = "last_schedule_update"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:clock-check-outline"

    def __init__(
        self,
        coordinator: VictronChargeControlCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_last_schedule_update"

    @callback
    def _handle_coordinator_update(self) -> None:
        data: ChargeControlData | None = self.coordinator.data
        if data is None:
            self._attr_native_value = None
        else:
            self._attr_native_value = data.last_schedule_update
        self.async_write_ha_state()

    @property
    def native_value(self) -> datetime | None:
        data = self.coordinator.data
        return data.last_schedule_update if data else None


class GridFeedInStatusSensor(VictronCCBaseSensor):
    """Sensor showing whether grid feed-in is in default or reduced mode."""

    _attr_translation_key = "grid_feed_in_status"
    _attr_icon = "mdi:transmission-tower"

    def __init__(
        self,
        coordinator: VictronChargeControlCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_grid_feed_in_status"

    @callback
    def _handle_coordinator_update(self) -> None:
        data: ChargeControlData | None = self.coordinator.data
        self._attr_extra_state_attributes = {
            "applied_max_grid_feed_in": data.applied_max_grid_feed_in if data else None,
        }
        self.async_write_ha_state()

    @property
    def native_value(self) -> str:
        data = self.coordinator.data
        if data is None:
            return "default"
        if data.grid_feed_in_price_unavailable:
            return "Price unavailable"
        return "reduced" if data.grid_feed_in_active else "default"


class SolarSurplusMeanSensor(VictronCCBaseSensor):
    """Sensor showing the 15-minute sliding mean of the configured solar surplus sensor (W)."""

    _attr_translation_key = "solar_surplus_mean"
    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_icon = "mdi:solar-power"

    def __init__(
        self,
        coordinator: VictronChargeControlCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_solar_surplus_mean"

    @property
    def available(self) -> bool:
        return self.coordinator.solar_surplus_entity is not None and super().available

    @callback
    def _handle_coordinator_update(self) -> None:
        data: ChargeControlData | None = self.coordinator.data
        if data is None or data.solar_surplus_mean is None:
            self._attr_native_value = None
        else:
            self._attr_native_value = round(data.solar_surplus_mean, 1)
        self._attr_extra_state_attributes = {
            "source_entity": self.coordinator.solar_surplus_entity,
            "window_minutes": 15,
            "window_samples": data.solar_surplus_window_samples if data else 0,
        }
        self.async_write_ha_state()

    @property
    def native_value(self) -> float | None:
        data = self.coordinator.data
        if data is None or data.solar_surplus_mean is None:
            return None
        return round(data.solar_surplus_mean, 1)


class SolarSurplusStatusSensor(VictronCCBaseSensor):
    """Sensor showing the SOC discharge stage: normal, solar-only, or blocked."""

    _attr_translation_key = "solar_surplus_status"
    _attr_icon = "mdi:solar-power-variant"

    def __init__(
        self,
        coordinator: VictronChargeControlCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_solar_surplus_status"

    @property
    def available(self) -> bool:
        return self.coordinator.solar_surplus_entity is not None and super().available

    @callback
    def _handle_coordinator_update(self) -> None:
        data: ChargeControlData | None = self.coordinator.data
        self._attr_native_value = self.native_value
        self._attr_extra_state_attributes = {
            "source_entity": self.coordinator.solar_surplus_entity,
            "solar_surplus_mean": (
                round(data.solar_surplus_mean, 1) if data and data.solar_surplus_mean is not None else None
            ),
            "window_samples": data.solar_surplus_window_samples if data else 0,
        }
        self.async_write_ha_state()

    @property
    def native_value(self) -> str:
        data = self.coordinator.data
        if data is None:
            return "off"
        if data.discharge_blocked_by_soc:
            return "blocked"
        return "solar_only" if data.discharge_solar_only else "normal"
