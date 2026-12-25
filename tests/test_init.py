"""Tests for the Victron Charge Control __init__ module."""

from __future__ import annotations

from types import MappingProxyType
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.exceptions import ConfigEntryError, ServiceValidationError
from homeassistant.helpers import issue_registry as ir

from custom_components.victron_charge_control import (
    async_migrate_entry,
    async_unload_entry,
)
from custom_components.victron_charge_control.const import (
    CARD_REGISTERED_KEY,
    DOMAIN,
)

from .conftest import MOCK_CONFIG_DATA, MOCK_ENTRY_ID
from .test_gx_actions import MODE, OPTIMIZED, configured_entry, set_mode
from .test_gx_flow import controller_hass as controller_hass, gx as gx
from .test_gx_replay import writes as writes


@pytest.fixture
def mock_entry():
    """Create a mock config entry for init tests."""
    entry = MagicMock()
    entry.entry_id = MOCK_ENTRY_ID
    entry.data = dict(MOCK_CONFIG_DATA)
    entry.runtime_data.stop = AsyncMock()
    entry.add_update_listener = MagicMock(return_value=MagicMock())
    entry.async_on_unload = MagicMock()
    return entry


async def test_newer_entry_schema_cannot_be_downgraded(mock_hass, mock_entry):
    mock_entry.version = 2
    assert not await async_migrate_entry(mock_hass, mock_entry)
    mock_hass.config_entries.async_update_entry.assert_not_called()


@pytest.mark.parametrize("invalid", ["1e2", "9" * 309])
async def test_legacy_invalid_and_zero_rates_migrate_independently(mock_hass, mock_entry, invalid):
    mock_entry.version = mock_entry.minor_version = 1
    mock_entry.options = {"buy_price": invalid, "sell_price": "0", "custom": 123}
    assert await async_migrate_entry(mock_hass, mock_entry)
    mock_hass.config_entries.async_update_entry.assert_called_once_with(
        mock_entry, data={
            **MOCK_CONFIG_DATA, "export_price_formula": "0",
            "migration_pending": True,
        },
        options={"custom": 123}, minor_version=3,
    )


async def test_unbound_entry_with_overlapping_old_actuators_needs_repairs(controller_hass):
    """Missing migration flags must not bypass Repairs or require fixing obsolete IDs."""
    hass = controller_hass
    data = {**MOCK_CONFIG_DATA, "ac_grid_setpoint_entity": "number.grid_setpoint"}
    entry = ConfigEntry(
        domain=DOMAIN, title="Saved controller", data=data, options={},
        version=1, minor_version=3, source="user", unique_id=DOMAIN,
        discovery_keys=MappingProxyType({}), subentries_data=None,
    )
    await hass.config_entries.async_add(entry)
    assert entry.state is ConfigEntryState.LOADED
    assert entry.data["migration_pending"]
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"gx_migration_{entry.entry_id}").is_fixable
    assert (await hass.config_entries.options.async_init(entry.entry_id))["reason"] == "migration_required"
    await set_mode(hass, "off")
    with pytest.raises(ServiceValidationError, match="migration"):
        await set_mode(hass, "auto")
    assert hass.states.is_state(MODE, "off")


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_platform_failure_allows_clean_setup_retry(controller_hass, gx, writes):
    hass = controller_hass
    entry = configured_entry(hass, gx)
    with patch.object(hass.config_entries, "async_forward_entry_setups", side_effect=ConfigEntryError):
        await hass.config_entries.async_add(entry)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert not hass.services.has_service(DOMAIN, "set_gx_mode")
    assert not hass.services.has_service(DOMAIN, "clear_schedule")
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert hass.states.is_state(MODE, "off")
    await hass.services.async_call(DOMAIN, "clear_schedule", blocking=True)
    assert writes == []


class TestAsyncUnloadEntry:
    """Tests for async_unload_entry."""

    @pytest.mark.asyncio
    @patch("custom_components.victron_charge_control.async_unload_services")
    async def test_unload_entry(self, mock_unload_services, mock_hass, mock_entry):
        mock_coordinator = MagicMock()
        mock_coordinator.async_shutdown = AsyncMock()
        mock_hass.data[DOMAIN] = {
            mock_entry.entry_id: mock_coordinator,
            CARD_REGISTERED_KEY: True,
        }

        result = await async_unload_entry(mock_hass, mock_entry)

        assert result is True
        mock_coordinator.async_shutdown.assert_called_once()
        assert mock_entry.entry_id not in mock_hass.data.get(DOMAIN, {})
        # The card_registered flag is preserved across entry unload.
        assert CARD_REGISTERED_KEY in mock_hass.data[DOMAIN]

    @pytest.mark.asyncio
    @patch("custom_components.victron_charge_control.async_unload_services")
    async def test_unload_last_entry_unloads_services(
        self, mock_unload_services, mock_hass, mock_entry
    ):
        mock_coordinator = MagicMock()
        mock_coordinator.async_shutdown = AsyncMock()
        mock_hass.data[DOMAIN] = {
            mock_entry.entry_id: mock_coordinator,
            CARD_REGISTERED_KEY: True,
        }

        await async_unload_entry(mock_hass, mock_entry)

        mock_unload_services.assert_called_once_with(mock_hass)
        # DOMAIN remains in hass.data because the card is still registered.
        assert DOMAIN in mock_hass.data

    @pytest.mark.asyncio
    @patch("custom_components.victron_charge_control.async_unload_services")
    async def test_unload_not_last_entry(self, mock_unload_services, mock_hass, mock_entry):
        mock_coordinator = MagicMock()
        mock_coordinator.async_shutdown = AsyncMock()
        other_coordinator = MagicMock()
        mock_hass.data[DOMAIN] = {
            mock_entry.entry_id: mock_coordinator,
            "other_entry": other_coordinator,
            CARD_REGISTERED_KEY: True,
        }

        await async_unload_entry(mock_hass, mock_entry)

        mock_unload_services.assert_not_called()
        assert DOMAIN in mock_hass.data

    @pytest.mark.asyncio
    async def test_unload_failure(self, mock_hass, mock_entry):
        mock_hass.config_entries.async_unload_platforms = AsyncMock(return_value=False)
        mock_coordinator = MagicMock()
        mock_hass.data[DOMAIN] = {
            mock_entry.entry_id: mock_coordinator,
            CARD_REGISTERED_KEY: True,
        }

        result = await async_unload_entry(mock_hass, mock_entry)

        assert result is False
        assert mock_entry.entry_id in mock_hass.data[DOMAIN]
