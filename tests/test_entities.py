"""Tests for sensor, number, select, switch, button, and text platforms."""

from __future__ import annotations

from tests.slots import public_slot, public_day

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

import pytest

from homeassistant.components.number import NumberMode
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.components.recorder.db_schema import StateAttributes
from homeassistant.const import EntityCategory, UnitOfEnergy, UnitOfPower, UnitOfTime

from custom_components.victron_charge_control.const import (
    ACTION_CHARGE,
    ACTION_IDLE,
    ACTION_PV_CHARGE,
    CONF_POWER_LIMIT,
    CONTROL_MODES,
    DEFAULT_BLOCKED_CHARGING_HOURS,
    DEFAULT_BLOCKED_DISCHARGING_HOURS,
    DEFAULT_CHARGE_POWER,
    DEFAULT_MIN_SOC,
    DEFAULT_PV_CHARGE_SHARE,
    DEFAULT_REPLAN_HOURS,
    DOMAIN,
    MODE_AUTO,
    MODE_OFF,
)
from custom_components.victron_charge_control.coordinator import ChargeControlData
from custom_components.victron_charge_control.forecast import ForecastSnapshot
from custom_components.victron_charge_control.number import (
    NUMBERS,
    VictronCCNumber,
)
from custom_components.victron_charge_control.select import ControlModeSelect
from custom_components.victron_charge_control.sensor import (
    ChargePlanSensor,
    DesiredActionSensor,
    GridEnergyCostSensor,
    GridEnergySensor,
    LastScheduleUpdateSensor,
    ScheduleSensor,
    SolarForecastBaseSensor,
    SolarForecastCoverageSensor,
    SolarForecastLastUpdatedSensor,
    SolarForecastStatusSensor,
    TargetSetpointSensor,
)
from custom_components.victron_charge_control.switch import (
    SWITCHES,
    VictronCCSwitch,
)
from custom_components.victron_charge_control.button import RecalculateScheduleButton
from custom_components.victron_charge_control.text import (
    BlockedChargingHoursText,
    BlockedDischargingHoursText,
    ReplanHoursText,
    _parse_hours,
    _format_hours,
)

from .conftest import MOCK_CONFIG_DATA_WITH_COST, MockConfigEntry


# ======================================================================
# Sensor entities
# ======================================================================


class TestSolarForecastSensors:
    """Forecast sensors subscribe to their own coordinator and expose safe diagnostics."""

    @pytest.mark.parametrize(
        "status", ["disabled", "not_detected", "unavailable", "invalid_data", "incomplete", "stale", "ready"]
    )
    def test_status_remains_readable_with_main_and_forecast_failures(self, coordinator, status):
        coordinator.last_update_success = False
        forecast = coordinator.forecast_coordinator
        forecast.last_update_success = False
        forecast.data = ForecastSnapshot(status=status, reason="Concise explanation")
        sensor = SolarForecastStatusSensor(forecast, MockConfigEntry())

        assert sensor.coordinator is forecast
        assert sensor.available
        assert sensor.native_value == status
        assert sensor.entity_category == EntityCategory.DIAGNOSTIC
        assert sensor.device_info["identifiers"] == {(DOMAIN, MockConfigEntry().entry_id)}
        assert set(sensor.extra_state_attributes) == {
            "source_entry_id", "discovered_entity_ids", "coverage_start", "coverage_end", "reason"
        }

    @pytest.mark.asyncio
    async def test_platform_adds_forecast_sensors_and_updates_from_forecast(self, coordinator):
        from custom_components.victron_charge_control.sensor import async_setup_entry

        entry = MockConfigEntry()
        coordinator.hass.data[DOMAIN] = {entry.entry_id: coordinator}
        add_entities = MagicMock()
        await async_setup_entry(coordinator.hass, entry, add_entities)
        sensors = [sensor for sensor in add_entities.call_args.args[0] if isinstance(sensor, SolarForecastBaseSensor)]
        assert len(sensors) == 3
        forecast = coordinator.forecast_coordinator
        updated = datetime(2026, 10, 15, 8, tzinfo=timezone.utc)
        forecast.data = ForecastSnapshot(
            status="ready", usable=True, source_entry_id="solcast_entry",
            discovered_entity_ids=("sensor.renamed_forecast",), source_updated_at=updated,
            coverage_start=updated, coverage_end=updated, coverage_hours=17.5,
        )
        by_key = {sensor.translation_key: sensor for sensor in sensors}
        assert by_key["solar_forecast_status"].native_value == "ready"
        assert by_key["solar_forecast_status"].extra_state_attributes["source_entry_id"] == "solcast_entry"
        timestamp = by_key["solar_forecast_last_updated"]
        assert isinstance(timestamp, SolarForecastLastUpdatedSensor)
        assert timestamp.native_value == updated
        assert timestamp.device_class == SensorDeviceClass.TIMESTAMP
        assert timestamp.extra_state_attributes is None
        coverage = by_key["solar_forecast_coverage"]
        assert isinstance(coverage, SolarForecastCoverageSensor)
        assert coverage.native_value == 17.5
        assert coverage.native_unit_of_measurement == UnitOfTime.HOURS
        assert coverage.extra_state_attributes is None
        for sensor in sensors:
            sensor.async_write_ha_state = MagicMock()
            await sensor.async_added_to_hass()
        forecast.async_update_listeners()
        for sensor in sensors:
            sensor.async_write_ha_state.assert_called_once()
            await sensor.async_will_remove_from_hass()


class TestDesiredActionSensor:
    """Tests for the DesiredActionSensor."""

    def test_native_value_from_data(self, coordinator):
        coordinator.data = ChargeControlData(desired_action=ACTION_CHARGE)
        entry = MockConfigEntry()
        sensor = DesiredActionSensor(coordinator, entry)
        assert sensor.native_value == ACTION_CHARGE

    def test_native_value_no_data(self, coordinator):
        coordinator.data = None
        entry = MockConfigEntry()
        sensor = DesiredActionSensor(coordinator, entry)
        assert sensor.native_value == "idle"

    def test_unique_id(self, coordinator):
        entry = MockConfigEntry()
        sensor = DesiredActionSensor(coordinator, entry)
        assert sensor.unique_id == f"{entry.entry_id}_desired_action"

    def test_pv_charge_icon_and_attribute(self, coordinator):
        coordinator.data = ChargeControlData(
            desired_action=ACTION_PV_CHARGE,
            pv_charge_hours=[{"date": "2026-05-02", "hour": 12}],
        )
        entry = MockConfigEntry()
        sensor = DesiredActionSensor(coordinator, entry)
        sensor.hass = coordinator.hass
        sensor.async_write_ha_state = MagicMock()
        assert sensor.native_value == ACTION_PV_CHARGE
        sensor._handle_coordinator_update()
        assert sensor._attr_icon == "mdi:solar-power-variant"
        assert sensor._attr_extra_state_attributes["pv_charge_hours"] == [
            {"date": "2026-05-02", "hour": 12}
        ]


class TestTargetSetpointSensor:
    """Tests for the TargetSetpointSensor."""

    def test_native_value_from_data(self, coordinator):
        coordinator.data = ChargeControlData(target_setpoint=3000.0)
        entry = MockConfigEntry()
        sensor = TargetSetpointSensor(coordinator, entry)
        assert sensor.native_value == 3000.0

    def test_native_value_no_data(self, coordinator):
        coordinator.data = None
        entry = MockConfigEntry()
        sensor = TargetSetpointSensor(coordinator, entry)
        assert sensor.native_value == 0.0

    def test_calculation_from_same_snapshot(self, coordinator):
        calculation = {
            "setting_w": 3000.0, "pv_charge_w": 0.0, "surplus_w": 0.0,
            "grid_consumer_w": 250.0, "limits_w": 0.0,
        }
        coordinator.data = ChargeControlData(
            target_setpoint=3250.0, setpoint_calculation=calculation,
        )
        coordinator.charge_power = 5000.0
        sensor = TargetSetpointSensor(coordinator, MockConfigEntry())
        sensor.async_write_ha_state = MagicMock()
        sensor._handle_coordinator_update()
        assert sensor.native_value == 3250.0
        assert sensor.extra_state_attributes == {"calculation": calculation}
        coordinator.data = None
        sensor._handle_coordinator_update()
        assert sensor.extra_state_attributes == {"calculation": None}

    def test_calculation_before_first_update(self, coordinator):
        sensor = TargetSetpointSensor(coordinator, MockConfigEntry())
        assert sensor.extra_state_attributes == {"calculation": None}


class TestScheduleSensor:
    """Tests for the ScheduleSensor."""

    def test_charge_hours(self, coordinator):
        coordinator.data = ChargeControlData(
            charge_hours=[{"date": "2026-05-02", "hour": 1}, {"date": "2026-05-02", "hour": 2}, {"date": "2026-05-02", "hour": 3}]
        )
        entry = MockConfigEntry()
        sensor = ScheduleSensor(coordinator, entry, "charge")
        assert sensor.native_value == "2026-05-02:1,2,3"

    def test_discharge_hours(self, coordinator):
        coordinator.data = ChargeControlData(
            discharge_hours=[{"date": "2026-05-02", "hour": 20}, {"date": "2026-05-02", "hour": 21}]
        )
        entry = MockConfigEntry()
        sensor = ScheduleSensor(coordinator, entry, "discharge")
        assert sensor.native_value == "2026-05-02:20,21"

    def test_pv_charge_hours(self, coordinator):
        coordinator.data = ChargeControlData(
            pv_charge_hours=[{"date": "2026-05-02", "hour": 12}, {"date": "2026-05-02", "hour": 13}]
        )
        entry = MockConfigEntry()
        sensor = ScheduleSensor(coordinator, entry, "pv_charge")
        assert sensor.native_value == "2026-05-02:12,13"
        assert sensor._attr_icon == "mdi:solar-power-variant"
        assert sensor.unique_id == f"{entry.entry_id}_pv_charge_hours"

    def test_multi_day_charge_hours(self, coordinator):
        coordinator.data = ChargeControlData(
            charge_hours=[
                {"date": "2026-05-02", "hour": 2}, {"date": "2026-05-02", "hour": 3},
                {"date": "2026-05-03", "hour": 1}, {"date": "2026-05-03", "hour": 4},
            ]
        )
        entry = MockConfigEntry()
        sensor = ScheduleSensor(coordinator, entry, "charge")
        assert sensor.native_value == "2026-05-02:2,3|2026-05-03:1,4"

    def test_blocked_charging_hours(self, coordinator):
        coordinator.data = ChargeControlData(blocked_charging_hours=[18, 19])
        entry = MockConfigEntry()
        sensor = ScheduleSensor(coordinator, entry, "blocked_charging")
        assert sensor.native_value == "18,19"

    def test_empty_schedule(self, coordinator):
        coordinator.data = ChargeControlData()
        entry = MockConfigEntry()
        sensor = ScheduleSensor(coordinator, entry, "charge")
        assert sensor.native_value == ""

    def test_no_data(self, coordinator):
        coordinator.data = None
        entry = MockConfigEntry()
        sensor = ScheduleSensor(coordinator, entry, "charge")
        assert sensor.native_value == ""


class TestChargePlanSensor:
    """Tests for the ChargePlanSensor."""

    def test_native_value_with_data(self, coordinator):
        coordinator.data = ChargeControlData(
            charge_hours=[public_slot("2026-05-02", 1), public_slot("2026-05-02", 2)],
            discharge_hours=[public_slot("2026-05-02", 20)],
        )
        entry = MockConfigEntry()
        sensor = ChargePlanSensor(coordinator, entry)
        assert sensor.native_value == "2 charge, 1 discharge"

    def test_native_value_no_data(self, coordinator):
        coordinator.data = None
        entry = MockConfigEntry()
        sensor = ChargePlanSensor(coordinator, entry)
        assert sensor.native_value == "unknown"

    @patch("custom_components.victron_charge_control.sensor.dt_util")
    def test_build_plan(self, mock_dt_util, coordinator):
        from datetime import datetime, timezone
        mock_dt_util.now.return_value = datetime(2026, 5, 2, 12, 0, tzinfo=timezone.utc)
        coordinator.data = ChargeControlData(
            charge_hours=[public_slot("2026-05-02", 2)],
            discharge_hours=[public_slot("2026-05-02", 20)],
            blocked_charging_hours=[5],
            blocked_discharging_hours=[5],
            prices_today=public_day("2026-05-02", {2: 5.0, 20: 25.0}),
            prices_tomorrow=public_day("2026-05-03"),
        )
        entry = MockConfigEntry()
        sensor = ChargePlanSensor(coordinator, entry)
        plan = sensor._build_plan(coordinator.data)
        # Plan now covers today (24h) + tomorrow (24h) = 48 entries
        assert len(plan) == 48
        # Find today's entries (first 24)
        today_plan = [p for p in plan if p["date"] == "2026-05-02"]
        assert today_plan[2]["action"] == "charge"
        assert today_plan[2]["price"] == 5.0
        assert today_plan[20]["action"] == "discharge"
        assert today_plan[5]["action"] == "blocked"
        assert today_plan[10]["action"] == "idle"

    def test_native_value_includes_pv_charge_only_when_present(self, coordinator):
        coordinator.data = ChargeControlData(
            charge_hours=[public_slot("2026-05-02", 1)],
        )
        entry = MockConfigEntry()
        sensor = ChargePlanSensor(coordinator, entry)
        # No pv_charge hours -> summary unchanged from legacy format
        assert sensor.native_value == "1 charge, 0 discharge"

        coordinator.data = ChargeControlData(
            charge_hours=[public_slot("2026-05-02", 1)],
            pv_charge_hours=[public_slot("2026-05-02", 12), public_slot("2026-05-02", 13)],
        )
        assert sensor.native_value == "1 charge, 0 discharge, 2 pv_charge"

    @patch("custom_components.victron_charge_control.sensor.dt_util")
    def test_build_plan_includes_pv_charge(self, mock_dt_util, coordinator):
        from datetime import datetime, timezone
        mock_dt_util.now.return_value = datetime(2026, 5, 2, 12, 0, tzinfo=timezone.utc)
        coordinator.data = ChargeControlData(
            charge_hours=[public_slot("2026-05-02", 2)],
            pv_charge_hours=[public_slot("2026-05-02", 12)],
            prices_today=public_day("2026-05-02"),
            prices_tomorrow=public_day("2026-05-03"),
        )
        entry = MockConfigEntry()
        sensor = ChargePlanSensor(coordinator, entry)
        plan = sensor._build_plan(coordinator.data)
        today_plan = [p for p in plan if p["date"] == "2026-05-02"]
        assert today_plan[12]["action"] == "pv_charge"
        assert today_plan[2]["action"] == "charge"
        assert today_plan[10]["action"] == "idle"
        # pv_charge_hours also surfaced as an attribute
        sensor.hass = coordinator.hass
        sensor.async_write_ha_state = MagicMock()
        sensor._handle_coordinator_update()
        assert sensor._attr_extra_state_attributes["pv_charge_hours"] == [
            public_slot("2026-05-02", 12)
        ]


@pytest.mark.parametrize(("minutes", "hours"), [(60, 48), (15, 48), (60, 49), (15, 49)])
def test_recorder_omits_large_schedule_arrays(coordinator, minutes, hours):
    """Keep complete live data while HA records only small attributes."""
    start = datetime(2026, 10, 24 if hours == 49 else 21, 22, tzinfo=timezone.utc)
    zone = ZoneInfo("Europe/Vienna")
    coordinator.hass.config.time_zone = "Europe/Vienna"
    periods = []
    for index in range(hours * 60 // minutes):
        begin = start + timedelta(minutes=index * minutes)
        local = begin.astimezone(zone)
        periods.append({
            "date": local.date().isoformat(), "hour": local.hour, "minute": local.minute,
            "start_time": begin.isoformat(), "end_time": (begin + timedelta(minutes=minutes)).isoformat(),
            "price": 12.34,
        })
    coordinator.data = ChargeControlData(
        prices_today=periods, charge_hours=periods[::3], discharge_hours=periods[1::3],
        pv_charge_hours=periods[2::3], blocked_charging_hours=[1], blocked_discharging_hours=[2],
        price_reference_min=1.0, price_reference_max=42.0,
    )
    plan = ChargePlanSensor(coordinator, MockConfigEntry())
    plan.async_write_ha_state = MagicMock()
    plan._handle_coordinator_update()
    sensors = [(plan, {"plan", "charge_hours", "discharge_hours", "pv_charge_hours"})]
    sensors += [(ScheduleSensor(coordinator, MockConfigEntry(), kind), {"slots"})
                for kind in ("charge", "discharge", "pv_charge")]
    assert len(plan.extra_state_attributes["plan"]) == len(periods)
    for sensor, excluded in sensors:
        live = sensor.extra_state_attributes
        assert excluded <= live.keys()
        if isinstance(sensor, ScheduleSensor):
            assert live["slots"] == getattr(coordinator.data, f"{sensor._schedule_type}_hours")
        else:
            for key in excluded - {"plan"}:
                assert live[key] == getattr(coordinator.data, key)
        state = SimpleNamespace(attributes=live, state_info={
            "unrecorded_attributes": sensor._Entity__combined_unrecorded_attributes,
        })
        event = SimpleNamespace(data={"new_state": state})
        recorded = StateAttributes.shared_attrs_bytes_from_event(event, None)
        assert len(recorded) < 16384
        assert json.loads(recorded) == {key: value for key, value in live.items() if key not in excluded}
        assert sensor.native_value


class TestLastScheduleUpdateSensor:
    """Tests for the LastScheduleUpdateSensor."""

    def test_no_data(self, coordinator):
        coordinator.data = None
        entry = MockConfigEntry()
        sensor = LastScheduleUpdateSensor(coordinator, entry)
        assert sensor.native_value is None


class TestGridEnergyCostSensor:
    """Tests for grid energy cost and revenue sensors."""

    def test_grid_cost_native_value(self, coordinator):
        coordinator.update_entity_references(MOCK_CONFIG_DATA_WITH_COST)
        coordinator._grid_energy_cost = 12.34
        entry = MockConfigEntry(data=dict(MOCK_CONFIG_DATA_WITH_COST))
        sensor = GridEnergyCostSensor(coordinator, entry, "grid_cost")
        assert sensor.native_value == 12.34

    def test_grid_revenue_native_value(self, coordinator):
        coordinator.update_entity_references(MOCK_CONFIG_DATA_WITH_COST)
        coordinator._grid_energy_revenue = 4.56
        entry = MockConfigEntry(data=dict(MOCK_CONFIG_DATA_WITH_COST))
        sensor = GridEnergyCostSensor(coordinator, entry, "grid_revenue")
        assert sensor.native_value == 4.56

    def test_no_configured_entity_is_unavailable(self, coordinator):
        entry = MockConfigEntry()
        sensor = GridEnergyCostSensor(coordinator, entry, "grid_cost")
        assert sensor.native_value is None
        assert sensor.available is False

    def test_unique_ids(self, coordinator):
        entry = MockConfigEntry(data=dict(MOCK_CONFIG_DATA_WITH_COST))
        cost = GridEnergyCostSensor(coordinator, entry, "grid_cost")
        revenue = GridEnergyCostSensor(coordinator, entry, "grid_revenue")
        assert cost.unique_id == f"{entry.entry_id}_grid_energy_cost"
        assert revenue.unique_id == f"{entry.entry_id}_grid_energy_revenue"

    @pytest.mark.parametrize(
        ("native_value", "state", "expected_total"),
        [(7.5, "NaN", 7.5), (float("nan"), "7.5", 7.5), (float("inf"), "-inf", 0.0)],
    )
    async def test_restore_state_updates_coordinator(self, coordinator, native_value, state, expected_total):
        coordinator.update_entity_references(MOCK_CONFIG_DATA_WITH_COST)
        entry = MockConfigEntry(data=dict(MOCK_CONFIG_DATA_WITH_COST))
        sensor = GridEnergyCostSensor(coordinator, entry, "grid_cost")
        sensor.async_get_last_sensor_data = AsyncMock(
            return_value=SimpleNamespace(native_value=native_value)
        )
        sensor.async_get_last_state = AsyncMock(
            return_value=SimpleNamespace(
                state=state,
                attributes={
                    "last_grid_consumption_kwh": 123.4,
                    "last_grid_feed_in_kwh": 45.6,
                    "last_cost_update": "2026-05-08T12:00:00+00:00",
                },
            )
        )

        await sensor._restore_cost_state()

        assert coordinator.grid_energy_cost == expected_total
        assert coordinator.last_grid_consumption_kwh == 123.4
        assert coordinator.last_grid_feed_in_kwh == 45.6
        coordinator.hass.async_create_task.assert_not_called()


class TestGridEnergySensor:
    """Tests for grid energy import and export sensors."""

    def test_grid_import_native_value(self, coordinator):
        coordinator.update_entity_references(MOCK_CONFIG_DATA_WITH_COST)
        coordinator._grid_energy_import = 12.34
        entry = MockConfigEntry(data=dict(MOCK_CONFIG_DATA_WITH_COST))
        sensor = GridEnergySensor(coordinator, entry, "grid_import")
        assert sensor.native_value == 12.34

    def test_grid_export_native_value(self, coordinator):
        coordinator.update_entity_references(MOCK_CONFIG_DATA_WITH_COST)
        coordinator._grid_energy_export = 4.56
        entry = MockConfigEntry(data=dict(MOCK_CONFIG_DATA_WITH_COST))
        sensor = GridEnergySensor(coordinator, entry, "grid_export")
        assert sensor.native_value == 4.56

    def test_metadata_supports_long_term_energy_statistics(self, coordinator):
        entry = MockConfigEntry(data=dict(MOCK_CONFIG_DATA_WITH_COST))
        sensor = GridEnergySensor(coordinator, entry, "grid_import")
        assert sensor.device_class == SensorDeviceClass.ENERGY
        assert sensor.state_class == SensorStateClass.TOTAL_INCREASING
        assert sensor.native_unit_of_measurement == UnitOfEnergy.KILO_WATT_HOUR

    def test_no_configured_entity_is_unavailable(self, coordinator):
        entry = MockConfigEntry()
        sensor = GridEnergySensor(coordinator, entry, "grid_import")
        assert sensor.native_value is None
        assert sensor.available is False

    def test_unique_ids(self, coordinator):
        entry = MockConfigEntry(data=dict(MOCK_CONFIG_DATA_WITH_COST))
        imported = GridEnergySensor(coordinator, entry, "grid_import")
        exported = GridEnergySensor(coordinator, entry, "grid_export")
        assert imported.unique_id == f"{entry.entry_id}_grid_energy_import"
        assert exported.unique_id == f"{entry.entry_id}_grid_energy_export"

    @pytest.mark.parametrize(
        ("native_value", "state", "expected_total"),
        [(7.5, "NaN", 7.5), (float("nan"), "7.5", 7.5), (float("inf"), "-inf", 0.0)],
    )
    async def test_restore_state_updates_coordinator(self, coordinator, native_value, state, expected_total):
        coordinator.update_entity_references(MOCK_CONFIG_DATA_WITH_COST)
        entry = MockConfigEntry(data=dict(MOCK_CONFIG_DATA_WITH_COST))
        sensor = GridEnergySensor(coordinator, entry, "grid_import")
        sensor.async_get_last_sensor_data = AsyncMock(
            return_value=SimpleNamespace(native_value=native_value)
        )
        sensor.async_get_last_state = AsyncMock(
            return_value=SimpleNamespace(
                state=state,
                attributes={
                    "last_grid_consumption_kwh": 123.4,
                    "last_grid_feed_in_kwh": 45.6,
                    "last_energy_update": "2026-05-08T12:00:00+00:00",
                },
            )
        )

        await sensor._restore_energy_state()

        assert coordinator.grid_energy_import == expected_total
        assert coordinator.last_grid_consumption_kwh == 123.4
        assert coordinator.last_grid_feed_in_kwh == 45.6
        coordinator.hass.async_create_task.assert_not_called()


# ======================================================================
# Number entities
# ======================================================================


class TestVictronCCNumber:
    """Tests for the configurable number entities."""

    def test_number_descriptions_count(self):
        assert len(NUMBERS) == 19

    @pytest.mark.parametrize("saved, expected", [
        (None, 0), ("unavailable", 0), ("nan", 0), ("-100", 0),
        ("100100", 0), ("20000", 20000), ("0", 0),
    ])
    async def test_peak_import_limit_is_restored_independently(self, coordinator, saved, expected):
        entry = MockConfigEntry()
        entry.options[CONF_POWER_LIMIT] = 6000
        coordinator.peak_import_limit = 0
        descriptions = {desc.key: desc for desc in NUMBERS}
        peak = VictronCCNumber(coordinator, entry, descriptions["peak_import_limit"])
        grid = VictronCCNumber(coordinator, entry, descriptions["max_grid_setpoint"])
        assert peak.native_value == 0
        assert (peak.native_min_value, peak.native_max_value, peak.native_step) == (0, 100000, 100)
        assert peak.mode == NumberMode.BOX
        assert peak.native_unit_of_measurement == UnitOfPower.WATT
        assert grid.native_max_value == 6000

        coordinator.async_request_refresh = AsyncMock()
        peak.async_get_last_state = AsyncMock(return_value=_last_state(saved) if saved is not None else None)
        peak.async_write_ha_state = MagicMock()
        grid_setpoint = grid.native_value
        with patch("homeassistant.helpers.update_coordinator.CoordinatorEntity.async_added_to_hass", new=AsyncMock()):
            await peak.async_added_to_hass()
        assert peak.native_value == expected
        coordinator.async_request_refresh.assert_not_awaited()

        await peak.async_set_native_value(30000)
        assert peak.native_value == 30000
        assert grid.native_value == grid_setpoint
        coordinator.async_request_refresh.assert_awaited_once()
        await peak.async_set_native_value(0)
        assert peak.native_value == 0
        assert grid.native_value == grid_setpoint

    def test_native_value_reads_coordinator(self, coordinator):
        entry = MockConfigEntry()
        desc = NUMBERS[0]  # min_soc
        number = VictronCCNumber(coordinator, entry, desc)
        assert number.native_value == DEFAULT_MIN_SOC

    @pytest.mark.asyncio
    async def test_set_native_value(self, coordinator):
        entry = MockConfigEntry()
        # Find charge_power description
        desc = next(d for d in NUMBERS if d.key == "charge_power")
        number = VictronCCNumber(coordinator, entry, desc)
        coordinator.async_request_refresh = AsyncMock()
        number.async_write_ha_state = MagicMock()

        await number.async_set_native_value(4000.0)

        assert coordinator.charge_power == 4000.0

    @pytest.mark.asyncio
    async def test_set_fractional_hour_duration(self, coordinator):
        entry = MockConfigEntry()
        desc = next(d for d in NUMBERS if d.key == "cheapest_hours")
        number = VictronCCNumber(coordinator, entry, desc)
        coordinator.async_request_refresh = AsyncMock()
        number.async_write_ha_state = MagicMock()

        await number.async_set_native_value(6.25)

        assert coordinator.cheapest_hours == 6.25
        assert desc.native_step == 0.25

    def test_unique_id(self, coordinator):
        entry = MockConfigEntry()
        desc = NUMBERS[0]
        number = VictronCCNumber(coordinator, entry, desc)
        assert number.unique_id == f"{entry.entry_id}_{desc.key}"

    def test_pv_charge_share_description(self, coordinator):
        desc = next(d for d in NUMBERS if d.key == "pv_charge_share")
        assert desc.coordinator_attr == "pv_charge_share"
        assert desc.default_value == DEFAULT_PV_CHARGE_SHARE
        assert desc.native_min_value == 0
        assert desc.native_max_value == 100
        entry = MockConfigEntry()
        number = VictronCCNumber(coordinator, entry, desc)
        assert number.native_value == DEFAULT_PV_CHARGE_SHARE

    @pytest.mark.asyncio
    async def test_set_pv_charge_share(self, coordinator):
        entry = MockConfigEntry()
        desc = next(d for d in NUMBERS if d.key == "pv_charge_share")
        number = VictronCCNumber(coordinator, entry, desc)
        coordinator.async_request_refresh = AsyncMock()
        number.async_write_ha_state = MagicMock()
        await number.async_set_native_value(40.0)
        assert coordinator.pv_charge_share == 40.0


# ======================================================================
# Select entity
# ======================================================================


class TestControlModeSelect:
    """Tests for the ControlModeSelect entity."""

    def test_current_option(self, coordinator):
        entry = MockConfigEntry()
        select = ControlModeSelect(coordinator, entry)
        coordinator.control_mode = MODE_OFF
        assert select.current_option == MODE_OFF

    @pytest.mark.asyncio
    async def test_select_option(self, coordinator):
        entry = MockConfigEntry()
        select = ControlModeSelect(coordinator, entry)
        coordinator.async_request_refresh = AsyncMock()
        select.async_write_ha_state = MagicMock()

        await select.async_select_option(MODE_AUTO)

        assert coordinator.control_mode == MODE_AUTO

    @pytest.mark.asyncio
    async def test_select_invalid_option_ignored(self, coordinator):
        entry = MockConfigEntry()
        select = ControlModeSelect(coordinator, entry)
        coordinator.control_mode = MODE_OFF
        coordinator.async_request_refresh = AsyncMock()

        await select.async_select_option("invalid_mode")

        assert coordinator.control_mode == MODE_OFF

    def test_options_list(self, coordinator):
        entry = MockConfigEntry()
        select = ControlModeSelect(coordinator, entry)
        assert select.options == CONTROL_MODES


# ======================================================================
# Switch entities
# ======================================================================


class TestVictronCCSwitch:
    """Tests for the toggle switch entities."""

    def test_switch_descriptions_count(self):
        assert len(SWITCHES) == 9

    def test_target_soc_switch_exposes_intervention(self, coordinator):
        desc = next(desc for desc in SWITCHES if desc.key == "target_soc_mode")
        switch = VictronCCSwitch(coordinator, MockConfigEntry(), desc)
        coordinator.data = None
        assert switch.extra_state_attributes["reserve_intervention"] == "none"
        assert switch.extra_state_attributes["peak_allowance_w"] is None
        assert switch.extra_state_attributes["peak_control_status"] == "disabled"
        assert switch.extra_state_attributes["peak_control_reason"] is None

        coordinator.data = SimpleNamespace(
            reserve_intervention="none", peak_allowance_w=8000.0,
            peak_control_status="monitoring_only", peak_control_reason="battery_missing",
        )
        assert switch.extra_state_attributes["reserve_intervention"] == "none"
        assert switch.extra_state_attributes["peak_allowance_w"] == 8000.0
        assert switch.extra_state_attributes["peak_control_status"] == "monitoring_only"
        assert switch.extra_state_attributes["peak_control_reason"] == "battery_missing"

        coordinator.data.reserve_intervention = "peak_trim"
        coordinator.data.peak_control_status = "available"
        coordinator.data.peak_control_reason = None
        assert switch.extra_state_attributes["reserve_intervention"] == "peak_trim"
        assert switch.extra_state_attributes["peak_control_status"] == "available"
        assert switch.extra_state_attributes["peak_control_reason"] is None

    def test_is_on(self, coordinator):
        entry = MockConfigEntry()
        desc = SWITCHES[0]  # charge_allowed
        switch = VictronCCSwitch(coordinator, entry, desc)
        coordinator.charge_allowed = True
        assert switch.is_on is True

    @pytest.mark.parametrize("mode", CONTROL_MODES)
    @pytest.mark.parametrize("enabled", [False, True])
    async def test_relative_toggle_replans_before_refresh_only_in_auto(self, coordinator, mode, enabled):
        desc = next(item for item in SWITCHES if item.key == "relative_auto_mode")
        switch = VictronCCSwitch(coordinator, MockConfigEntry(), desc)
        assert not switch.is_on
        assert not desc.default_value
        assert desc.translation_key == "relative_auto_mode"
        assert switch.unique_id.endswith("_relative_auto_mode")
        coordinator.control_mode = mode
        coordinator.relative_auto_mode = not enabled
        calls = []
        coordinator.calculate_auto_schedule = MagicMock(side_effect=lambda: calls.append(("plan", switch.is_on)))
        coordinator.async_request_refresh = AsyncMock(side_effect=lambda: calls.append(("refresh", switch.is_on)))
        switch.async_write_ha_state = MagicMock()
        await (switch.async_turn_on() if enabled else switch.async_turn_off())
        expected = [("plan", enabled)] if mode == MODE_AUTO else []
        assert calls == expected + [("refresh", enabled)]
        assert switch.is_on == enabled

    @pytest.mark.parametrize("state,expected", [("on", True), ("off", False), ("unavailable", False), (None, False)])
    async def test_relative_restore_never_replans_or_refreshes(self, coordinator, state, expected):
        desc = next(item for item in SWITCHES if item.key == "relative_auto_mode")
        switch = VictronCCSwitch(coordinator, MockConfigEntry(), desc)
        switch.async_get_last_state = AsyncMock(return_value=SimpleNamespace(state=state) if state else None)
        coordinator.control_mode = MODE_AUTO
        coordinator.calculate_auto_schedule = MagicMock()
        coordinator.async_request_refresh = AsyncMock()
        with patch("homeassistant.helpers.update_coordinator.CoordinatorEntity.async_added_to_hass", new=AsyncMock()):
            await switch.async_added_to_hass()
        assert switch.is_on == expected
        coordinator.calculate_auto_schedule.assert_not_called()
        coordinator.async_request_refresh.assert_not_called()

    @pytest.mark.asyncio
    async def test_turn_on(self, coordinator):
        entry = MockConfigEntry()
        desc = SWITCHES[0]  # charge_allowed
        switch = VictronCCSwitch(coordinator, entry, desc)
        coordinator.charge_allowed = False
        coordinator.async_request_refresh = AsyncMock()
        switch.async_write_ha_state = MagicMock()

        await switch.async_turn_on()

        assert coordinator.charge_allowed is True

    @pytest.mark.asyncio
    async def test_turn_off(self, coordinator):
        entry = MockConfigEntry()
        desc = SWITCHES[0]  # charge_allowed
        switch = VictronCCSwitch(coordinator, entry, desc)
        coordinator.charge_allowed = True
        coordinator.async_request_refresh = AsyncMock()
        switch.async_write_ha_state = MagicMock()

        await switch.async_turn_off()

        assert coordinator.charge_allowed is False


# ======================================================================
# Button entity
# ======================================================================


class TestRecalculateScheduleButton:
    """Tests for the RecalculateScheduleButton."""

    @pytest.mark.asyncio
    async def test_press(self, coordinator):
        entry = MockConfigEntry()
        button = RecalculateScheduleButton(coordinator, entry)
        coordinator.async_request_refresh = AsyncMock()
        coordinator.control_mode = MODE_AUTO
        coordinator.hass.states.get.return_value = None  # No EPEX data

        await button.async_press()

        coordinator.async_request_refresh.assert_called_once()

    def test_unique_id(self, coordinator):
        entry = MockConfigEntry()
        button = RecalculateScheduleButton(coordinator, entry)
        assert button.unique_id == f"{entry.entry_id}_recalculate_schedule"


# ======================================================================
# Text entities & helpers
# ======================================================================


class TestParseFormatHours:
    """Tests for _parse_hours and _format_hours helpers."""

    def test_parse_valid(self):
        assert _parse_hours("1, 2, 3") == [1, 2, 3]

    def test_parse_empty(self):
        assert _parse_hours("") == []

    def test_parse_whitespace(self):
        assert _parse_hours("  ") == []

    def test_parse_deduplicates(self):
        assert _parse_hours("5, 5, 5") == [5]

    def test_parse_filters_invalid(self):
        assert _parse_hours("1, abc, 25, 2") == [1, 2]

    def test_parse_sorts(self):
        assert _parse_hours("3, 1, 2") == [1, 2, 3]

    def test_format_hours(self):
        assert _format_hours([3, 1, 2]) == "1, 2, 3"

    def test_format_empty(self):
        assert _format_hours([]) == ""


class TestBlockedChargingHoursText:
    """Tests for BlockedChargingHoursText entity."""

    def test_native_value(self, coordinator):
        entry = MockConfigEntry()
        coordinator._blocked_charging_hours = [18, 19, 20]
        text = BlockedChargingHoursText(coordinator, entry)
        assert text.native_value == "18, 19, 20"

    @pytest.mark.asyncio
    async def test_set_value(self, coordinator):
        entry = MockConfigEntry()
        text = BlockedChargingHoursText(coordinator, entry)
        text.async_write_ha_state = MagicMock()

        await text.async_set_value("10, 11, 12")

        assert coordinator.blocked_charging_hours == [10, 11, 12]


class TestBlockedDischargingHoursText:
    """Tests for BlockedDischargingHoursText entity."""

    def test_native_value(self, coordinator):
        entry = MockConfigEntry()
        coordinator._blocked_discharging_hours = [15, 16]
        text = BlockedDischargingHoursText(coordinator, entry)
        assert text.native_value == "15, 16"

    @pytest.mark.asyncio
    async def test_set_value(self, coordinator):
        entry = MockConfigEntry()
        text = BlockedDischargingHoursText(coordinator, entry)
        text.async_write_ha_state = MagicMock()

        await text.async_set_value("7, 8")

        assert coordinator.blocked_discharging_hours == [7, 8]


class TestReplanHoursText:
    """Tests for ReplanHoursText entity."""

    def test_native_value(self, coordinator):
        entry = MockConfigEntry()
        coordinator._replan_hours = [18]
        text = ReplanHoursText(coordinator, entry)
        assert text.native_value == "18"

    @pytest.mark.asyncio
    async def test_set_value(self, coordinator):
        entry = MockConfigEntry()
        text = ReplanHoursText(coordinator, entry)
        text.async_write_ha_state = MagicMock()

        await text.async_set_value("6, 18")

        assert coordinator.replan_hours == [6, 18]


def _last_state(state: str | None):
    """Build a minimal async-get-last-state return value."""
    return SimpleNamespace(state=state)


class TestHoursRestoreLogic:
    """Tests for async_added_to_hass restore behaviour.

    These cover the bug where clearing every blocked hour (which persists
    state == "") was indistinguishable from "no saved state", so the
    coordinator was reset to the hardcoded defaults on every restart.
    """

    @pytest.mark.asyncio
    async def test_blocked_charging_no_last_state_uses_defaults(self, coordinator):
        entry = MockConfigEntry()
        text = BlockedChargingHoursText(coordinator, entry)
        text.async_get_last_state = AsyncMock(return_value=None)
        coordinator.set_blocked_charging_hours = MagicMock(wraps=coordinator.set_blocked_charging_hours)

        await text.async_added_to_hass()

        coordinator.set_blocked_charging_hours.assert_called_once_with(
            list(DEFAULT_BLOCKED_CHARGING_HOURS)
        )

    @pytest.mark.asyncio
    async def test_blocked_charging_empty_state_preserves_empty_list(self, coordinator):
        """The bug: empty string used to be conflated with no saved state."""
        entry = MockConfigEntry()
        text = BlockedChargingHoursText(coordinator, entry)
        text.async_get_last_state = AsyncMock(return_value=_last_state(""))
        coordinator.set_blocked_charging_hours = MagicMock(wraps=coordinator.set_blocked_charging_hours)

        await text.async_added_to_hass()

        coordinator.set_blocked_charging_hours.assert_called_once_with([])

    @pytest.mark.asyncio
    async def test_blocked_charging_unavailable_state_uses_defaults(self, coordinator):
        entry = MockConfigEntry()
        text = BlockedChargingHoursText(coordinator, entry)
        text.async_get_last_state = AsyncMock(return_value=_last_state("unavailable"))
        coordinator.set_blocked_charging_hours = MagicMock(wraps=coordinator.set_blocked_charging_hours)

        await text.async_added_to_hass()

        coordinator.set_blocked_charging_hours.assert_called_once_with(
            list(DEFAULT_BLOCKED_CHARGING_HOURS)
        )

    @pytest.mark.asyncio
    async def test_blocked_charging_explicit_value_restored(self, coordinator):
        entry = MockConfigEntry()
        text = BlockedChargingHoursText(coordinator, entry)
        text.async_get_last_state = AsyncMock(return_value=_last_state("18, 19, 20"))
        coordinator.set_blocked_charging_hours = MagicMock(wraps=coordinator.set_blocked_charging_hours)

        await text.async_added_to_hass()

        coordinator.set_blocked_charging_hours.assert_called_once_with([18, 19, 20])

    @pytest.mark.asyncio
    async def test_blocked_discharging_no_last_state_uses_defaults(self, coordinator):
        entry = MockConfigEntry()
        text = BlockedDischargingHoursText(coordinator, entry)
        text.async_get_last_state = AsyncMock(return_value=None)
        coordinator.set_blocked_discharging_hours = MagicMock(
            wraps=coordinator.set_blocked_discharging_hours
        )

        await text.async_added_to_hass()

        coordinator.set_blocked_discharging_hours.assert_called_once_with(
            list(DEFAULT_BLOCKED_DISCHARGING_HOURS)
        )

    @pytest.mark.asyncio
    async def test_blocked_discharging_empty_state_preserves_empty_list(self, coordinator):
        entry = MockConfigEntry()
        text = BlockedDischargingHoursText(coordinator, entry)
        text.async_get_last_state = AsyncMock(return_value=_last_state(""))
        coordinator.set_blocked_discharging_hours = MagicMock(
            wraps=coordinator.set_blocked_discharging_hours
        )

        await text.async_added_to_hass()

        coordinator.set_blocked_discharging_hours.assert_called_once_with([])

    @pytest.mark.asyncio
    async def test_blocked_discharging_explicit_value_restored(self, coordinator):
        entry = MockConfigEntry()
        text = BlockedDischargingHoursText(coordinator, entry)
        text.async_get_last_state = AsyncMock(return_value=_last_state("7, 8"))
        coordinator.set_blocked_discharging_hours = MagicMock(
            wraps=coordinator.set_blocked_discharging_hours
        )

        await text.async_added_to_hass()

        coordinator.set_blocked_discharging_hours.assert_called_once_with([7, 8])

    @pytest.mark.asyncio
    async def test_replan_no_last_state_uses_defaults(self, coordinator):
        entry = MockConfigEntry()
        text = ReplanHoursText(coordinator, entry)
        text.async_get_last_state = AsyncMock(return_value=None)
        coordinator.set_replan_hours = MagicMock(wraps=coordinator.set_replan_hours)

        await text.async_added_to_hass()

        coordinator.set_replan_hours.assert_called_once_with(list(DEFAULT_REPLAN_HOURS))

    @pytest.mark.asyncio
    async def test_replan_empty_state_preserves_empty_list(self, coordinator):
        entry = MockConfigEntry()
        text = ReplanHoursText(coordinator, entry)
        text.async_get_last_state = AsyncMock(return_value=_last_state(""))
        coordinator.set_replan_hours = MagicMock(wraps=coordinator.set_replan_hours)

        await text.async_added_to_hass()

        coordinator.set_replan_hours.assert_called_once_with([])

    @pytest.mark.asyncio
    async def test_replan_explicit_value_restored(self, coordinator):
        entry = MockConfigEntry()
        text = ReplanHoursText(coordinator, entry)
        text.async_get_last_state = AsyncMock(return_value=_last_state("6, 22"))
        coordinator.set_replan_hours = MagicMock(wraps=coordinator.set_replan_hours)

        await text.async_added_to_hass()

        coordinator.set_replan_hours.assert_called_once_with([6, 22])
