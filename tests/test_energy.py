"""Billing meter unit normalization and baseline compatibility."""

from unittest.mock import AsyncMock

import pytest

from custom_components.victron_charge_control.const import (
    CONF_GRID_CONSUMPTION_ENTITY,
    CONF_GRID_FEED_IN_ENERGY_ENTITY,
)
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
    assert attributes["last_grid_consumption_source"] == coordinator.grid_consumption_entity
    assert attributes["last_grid_feed_in_source"] == coordinator.grid_feed_in_energy_entity

    before = coordinator.grid_energy_import
    coordinator.hass.states.get.side_effect = {
        coordinator.grid_consumption_entity: MockState("100600", {"unit_of_measurement": "Wh"}),
    }.get
    coordinator._update_cost_tracking(0.25, None)
    assert coordinator.grid_energy_import == pytest.approx(before + (0.1 if units else 0))
    assert coordinator.last_grid_consumption_unit == "Wh"


@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("energy_first", [False, True])
async def test_restore_matches_each_meter_independently(coordinator, legacy, energy_first):
    coordinator.update_entity_references(MOCK_CONFIG_DATA_WITH_COST)
    entry = MockConfigEntry(data=MOCK_CONFIG_DATA_WITH_COST)
    cost = GridEnergyCostSensor(coordinator, entry, "grid_cost")
    energy = GridEnergySensor(coordinator, entry, "grid_export")
    import_source = coordinator.grid_consumption_entity
    export_source = coordinator.grid_feed_in_energy_entity
    for sensor, total, baselines, sources in (
        (cost, 17, (1, "kWh", 20, "kWh"), ("sensor.previous_import", export_source)),
        (energy, 23, (100, "Wh", 1, "Wh"), (import_source, "sensor.previous_export")),
    ):
        import_kwh, import_unit, export_kwh, export_unit = baselines
        attributes = {
            "last_grid_consumption_kwh": import_kwh,
            "last_grid_consumption_unit": import_unit,
            "last_grid_feed_in_kwh": export_kwh,
            "last_grid_feed_in_unit": export_unit,
            "source_entities": sources,
        }
        if not legacy:
            attributes.update(
                last_grid_consumption_source=sources[0], last_grid_feed_in_source=sources[1]
            )
        sensor.async_get_last_sensor_data = AsyncMock(return_value=None)
        sensor.async_get_last_state = AsyncMock(return_value=MockState(str(total), attributes))

    restore = (cost._restore_cost_state, energy._restore_energy_state)
    for restore_sensor in reversed(restore) if energy_first else restore:
        await restore_sensor()

    assert cost.native_value == 17
    assert energy.native_value == 23
    assert (coordinator.last_grid_consumption_kwh, coordinator.last_grid_consumption_unit) == (100, "Wh")
    assert (coordinator.last_grid_feed_in_kwh, coordinator.last_grid_feed_in_unit) == (20, "kWh")

    coordinator.hass.states.get.side_effect = {
        import_source: MockState("100100", {"unit_of_measurement": "Wh"}),
        export_source: MockState("20.2", {"unit_of_measurement": "kWh"}),
    }.get
    coordinator._update_cost_tracking(0.25, 0.10)
    assert (cost.native_value, energy.native_value) == pytest.approx((17.025, 23.2))


@pytest.mark.parametrize(
    ("sources", "export_baseline", "expected_import"),
    [
        ([], None, None),
        (["sensor.previous_import"], None, None),
        ([MOCK_CONFIG_DATA_WITH_COST[CONF_GRID_CONSUMPTION_ENTITY]], None, 100),
        ([MOCK_CONFIG_DATA_WITH_COST[CONF_GRID_CONSUMPTION_ENTITY]], 20, None),
    ],
)
async def test_legacy_source_list_requires_an_identifiable_meter(
    coordinator, sources, export_baseline, expected_import
):
    coordinator.update_entity_references(MOCK_CONFIG_DATA_WITH_COST)
    entry = MockConfigEntry(data=MOCK_CONFIG_DATA_WITH_COST)
    sensor = GridEnergySensor(coordinator, entry, "grid_import")
    sensor.async_get_last_sensor_data = AsyncMock(return_value=None)
    sensor.async_get_last_state = AsyncMock(return_value=MockState("17", {
        "source_entities": sources,
        "last_grid_consumption_kwh": 100,
        "last_grid_feed_in_kwh": export_baseline,
    }))

    await sensor._restore_energy_state()

    assert sensor.native_value == 17
    assert coordinator.last_grid_consumption_kwh == expected_import


@pytest.mark.parametrize("changed", [CONF_GRID_CONSUMPTION_ENTITY, CONF_GRID_FEED_IN_ENERGY_ENTITY])
def test_hot_replacement_rebaselines_only_changed_meter(coordinator, changed):
    config = MOCK_CONFIG_DATA_WITH_COST
    coordinator.update_entity_references(config)
    meter_keys = (CONF_GRID_CONSUMPTION_ENTITY, CONF_GRID_FEED_IN_ENERGY_ENTITY)
    states = {config[key]: MockState("100.1") for key in meter_keys}
    coordinator.hass.states.get.side_effect = states.get
    coordinator._update_cost_tracking(0.25, 0.10)

    other = meter_keys[1] if changed == meter_keys[0] else meter_keys[0]
    replacement = "sensor.replacement_meter"
    states.update({replacement: MockState("999"), config[other]: MockState("101.1")})
    coordinator.update_entity_references({**config, changed: replacement})
    coordinator._update_cost_tracking(0.25, 0.10)

    totals = (coordinator.grid_energy_import, coordinator.grid_energy_export)
    assert totals == ((0, 1) if changed == meter_keys[0] else (1, 0))
    states[replacement] = MockState("999.5")
    coordinator._update_cost_tracking(0.25, 0.10)
    assert (coordinator.grid_energy_import, coordinator.grid_energy_export) == (
        (0.5, 1) if changed == meter_keys[0] else (1, 0.5)
    )
