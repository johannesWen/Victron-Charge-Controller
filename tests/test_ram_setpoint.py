"""Dual-actuator lifecycle regressions using real HA refresh serialization."""

import asyncio

import pytest
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util

from custom_components.victron_charge_control import async_setup_entry
from custom_components.victron_charge_control.const import (
    ACTION_IDLE, CONF_AC_GRID_SETPOINT_ENTITY, MODE_FORCE_CHARGE, MODE_FORCE_DISCHARGE,
    MODE_MANUAL, MODE_OFF,
)
from .conftest import MOCK_CONFIG_DATA, MockConfigEntry, MockState
from .test_grid_consumer import consumer, solar_consumer  # noqa: F401


RAM = "number.ac_grid_setpoint"
PERMANENT = "number.grid_setpoint"


def writes(coord, entity=RAM):
    gx = coord.config_entry.runtime_data
    return [value for role, value in gx.writes if gx.sources[role] == entity]


@pytest.mark.parametrize("ram", [None, "", "sensor.wrong", PERMANENT])
async def test_old_or_invalid_entry_cannot_start(mock_hass, mock_store, ram):
    data = dict(MOCK_CONFIG_DATA)
    data.pop(CONF_AC_GRID_SETPOINT_ENTITY)
    if ram is not None:
        data[CONF_AC_GRID_SETPOINT_ENTITY] = ram
    entry = MockConfigEntry(data=data)
    mock_store._data = {"charge_hours": [{"date": "2026-10-30", "hour": 12}]}
    assert await async_setup_entry(mock_hass, entry)
    mock_hass.config_entries.async_forward_entry_setups.assert_not_awaited()
    mock_hass.services.async_call.assert_not_awaited()
    assert entry.runtime_data.writes == []
    assert not mock_store.save_calls
    assert entry.data == data
