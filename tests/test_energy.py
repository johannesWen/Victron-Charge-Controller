"""Billing meter unit normalization and baseline compatibility."""

from unittest.mock import AsyncMock

import pytest

from custom_components.victron_charge_control.energy import read_meter_delta
from custom_components.victron_charge_control.sensor import GridEnergyCostSensor, GridEnergySensor

from .conftest import MOCK_CONFIG_DATA_WITH_COST, MockConfigEntry, MockState

METER = "sensor.grid_energy"


def report(hass, reading, unit):
    hass.states.get.return_value = MockState(str(reading), {"unit_of_measurement": unit})


@pytest.mark.parametrize("unit", [None, "kWh"])
def test_legacy_baseline_remains_kwh(mock_hass, unit):
    report(mock_hass, 102, unit)
    assert read_meter_delta(mock_hass, METER, 100) == (102, 2, "kWh")


def test_wh_meter_delta_is_kwh(mock_hass):
    report(mock_hass, 100000, "Wh")
    baseline, delta, unit = read_meter_delta(mock_hass, METER, None)
    assert (baseline, delta, unit) == (100, None, "Wh")

    report(mock_hass, 100100, "Wh")
    new_baseline, delta, unit = read_meter_delta(mock_hass, METER, baseline, last_unit=unit)
    assert (new_baseline, unit) == (100.1, "Wh")
    assert delta == pytest.approx(0.1)
    assert read_meter_delta(mock_hass, METER, new_baseline, last_unit=unit) == (None, None, None)


def test_legacy_raw_wh_baseline_is_discarded_even_if_normalized_reading_is_larger(mock_hass):
    report(mock_hass, 1100000, "Wh")
    assert read_meter_delta(mock_hass, METER, 999) == (1100, None, "Wh")


@pytest.mark.parametrize(
    ("prior_unit", "unit", "reading", "normalized_unit"),
    [("kWh", "Wh", 300000, "Wh"), ("Wh", "kWh", 300, "kWh"), ("Wh", None, 300, "kWh")],
)
def test_meter_unit_change_rebaselines_without_billing(
    mock_hass, prior_unit, unit, reading, normalized_unit
):
    report(mock_hass, reading, unit)
    assert read_meter_delta(mock_hass, METER, 100, last_unit=prior_unit) == (300, None, normalized_unit)


def test_unsupported_explicit_unit_does_not_update_billing(mock_hass):
    report(mock_hass, 300, "MWh")
    assert read_meter_delta(mock_hass, METER, 100, last_unit="kWh") == (None, None, None)


@pytest.mark.parametrize(
    ("sensor_class", "tracker", "restore_method"),
    [
        (GridEnergyCostSensor, "grid_cost", "_restore_cost_state"),
        (GridEnergySensor, "grid_import", "_restore_energy_state"),
    ],
)
@pytest.mark.parametrize("units", [{}, {"last_grid_consumption_unit": "Wh", "last_grid_feed_in_unit": "kWh"}])
async def test_meter_baseline_unit_restoration_and_exposure(
    coordinator, sensor_class, tracker, restore_method, units
):
    coordinator.update_entity_references(MOCK_CONFIG_DATA_WITH_COST)
    sensor = sensor_class(coordinator, MockConfigEntry(data=MOCK_CONFIG_DATA_WITH_COST), tracker)
    baselines = {"last_grid_consumption_kwh": 100.5, "last_grid_feed_in_kwh": 20}
    state = MockState("17", {**baselines, **units})
    sensor.async_get_last_sensor_data = AsyncMock(return_value=None)
    sensor.async_get_last_state = AsyncMock(return_value=state)

    await getattr(sensor, restore_method)()

    assert sensor.native_value == 17
    attributes = sensor.extra_state_attributes
    for key, value in baselines.items():
        assert attributes[key] == value
    for key in ("last_grid_consumption_unit", "last_grid_feed_in_unit"):
        assert attributes[key] == units.get(key)

    before = coordinator.grid_energy_import
    coordinator.hass.states.get.side_effect = {
        coordinator.grid_consumption_entity: MockState("100600", {"unit_of_measurement": "Wh"}),
    }.get
    coordinator._update_cost_tracking(0.25, None)
    assert coordinator.grid_energy_import == pytest.approx(before + (0.1 if units else 0))
    assert coordinator.last_grid_consumption_unit == "Wh"
