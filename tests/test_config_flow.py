"""Tests for the Victron Charge Control config flow."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant import loader
from homeassistant.config_entries import ConfigEntries
from homeassistant.core import HomeAssistant
from homeassistant.helpers import frame

from custom_components import victron_charge_control as integration
from custom_components.victron_charge_control import config_flow  # noqa: F401

from custom_components.victron_charge_control.const import DOMAIN


@pytest.fixture
async def flow_hass(tmp_path, monkeypatch):
    """Exercise HA entry and flow lifecycles without platforms or device I/O."""
    hass = HomeAssistant(str(tmp_path))
    loader.async_setup(hass)
    monkeypatch.setattr(frame._hass, "hass", hass)
    hass.config_entries = ConfigEntries(hass, {})
    hass.config.components.add(DOMAIN)
    loaded = MagicMock(domain=DOMAIN, is_built_in=False, single_config_entry=True)
    loaded.async_get_component = AsyncMock(return_value=integration)
    loaded.async_get_platform = AsyncMock()
    hass.data[loader.DATA_CUSTOM_COMPONENTS] = {DOMAIN: loaded}
    with (
        patch("homeassistant.loader.async_get_integration", return_value=loaded),
        patch("homeassistant.config_entries.async_process_deps_reqs", new_callable=AsyncMock),
        patch.object(hass.config_entries, "_async_schedule_save"),
        patch.object(hass.config_entries, "async_update_issues"),
        patch.object(hass.config_entries, "async_forward_entry_setups", new_callable=AsyncMock),
        patch.object(hass.config_entries, "async_unload_platforms", return_value=True),
        patch.object(integration, "async_register_commands"),
        patch.object(integration, "_async_register_card", new_callable=AsyncMock),
        patch.object(integration, "async_setup_services", new_callable=AsyncMock),
        patch.object(integration, "async_unload_services", new_callable=AsyncMock),
        patch.object(integration, "Recorder", autospec=True),
        patch.object(integration, "VictronChargeControlCoordinator") as coordinator,
    ):
        coordinator.return_value.async_setup = AsyncMock()
        coordinator.return_value.async_shutdown = AsyncMock()
        coordinator.return_value.min_grid_setpoint = -5000
        coordinator.return_value.max_grid_setpoint = 5000
        coordinator.return_value.idle_setpoint = 0
        hass.states.async_set("sensor.epex_spot", "5", {"unit_of_measurement": "ct/kWh"})
        yield hass, coordinator
        await hass.async_block_till_done()
        await hass.async_stop()


async def test_manual_gx_setup_defaults_to_token_pairing(flow_hass):
    hass, _ = flow_hass
    manager = hass.config_entries.flow
    form = await manager.async_init(DOMAIN, context={"source": "user"})
    assert form["step_id"] == "connect"
    assert form["data_schema"]({"host": "gx.local"}) == {"host": "gx.local", "security": "pair"}
