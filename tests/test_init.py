"""Tests for the Victron Charge Control __init__ module."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.victron_charge_control import (
    async_migrate_entry,
    async_setup_entry,
    async_unload_entry,
)
from custom_components.victron_charge_control.const import (
    CARD_REGISTERED_KEY,
    CONF_REPLAN_TARIFFS,
    DOMAIN,
)

from .conftest import MOCK_CONFIG_DATA, MOCK_ENTRY_ID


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


async def test_legacy_invalid_and_zero_rates_migrate_independently(mock_hass, mock_entry):
    mock_entry.version = mock_entry.minor_version = 1
    mock_entry.options = {"buy_price": "1e2", "sell_price": "0", "custom": 123}
    assert await async_migrate_entry(mock_hass, mock_entry)
    mock_hass.config_entries.async_update_entry.assert_called_once_with(
        mock_entry, data={**MOCK_CONFIG_DATA, "export_price_formula": "0", CONF_REPLAN_TARIFFS: True},
        options={"custom": 123}, minor_version=2,
    )


class TestAsyncSetupEntry:
    """Tests for async_setup_entry."""

    async def test_saved_legacy_entry_stays_dormant(self, mock_hass, mock_entry):
        original = dict(mock_entry.data)
        assert await async_setup_entry(mock_hass, mock_entry)
        assert mock_entry.entry_id not in mock_hass.data.get(DOMAIN, {})
        assert original == mock_entry.data
        assert await async_unload_entry(mock_hass, mock_entry)
        mock_hass.services.async_call.assert_not_called()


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
