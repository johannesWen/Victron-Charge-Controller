"""Tests for Victron Charge Control services."""

from __future__ import annotations

from tests.slots import utc_slot

from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.exceptions import ServiceValidationError

from custom_components.victron_charge_control.const import (
    ACTION_CHARGE,
    ACTION_DISCHARGE,
    ACTION_IDLE,
    ACTION_PV_CHARGE,
    DOMAIN,
)
from custom_components.victron_charge_control.coordinator import VictronChargeControlCoordinator
from custom_components.victron_charge_control.services import (
    SERVICE_ADD_FIXED_PLAN,
    SERVICE_CALCULATE_SCHEDULE,
    SERVICE_CLEAR_SCHEDULE,
    SERVICE_REMOVE_FIXED_PLAN,
    SERVICE_SET_BLOCKED_CHARGING_HOURS,
    SERVICE_SET_BLOCKED_DISCHARGING_HOURS,
    SERVICE_SET_FIXED_PLAN_HOUR,
    SERVICE_SET_FIXED_PLAN_NAME,
    SERVICE_SET_HOUR_ACTION,
    SERVICE_TOGGLE_HOUR,
    _get_coordinator,
    async_setup_services,
    async_unload_services,
)

from .test_gx_flow import controller_hass as controller_hass


class TestGetCoordinator:
    """Tests for the _get_coordinator helper."""

    def test_returns_coordinator(self, mock_hass, coordinator):
        mock_hass.data[DOMAIN] = {"entry1": coordinator}
        result = _get_coordinator(mock_hass)
        assert result is coordinator

    def test_returns_none_when_no_domain(self, mock_hass):
        result = _get_coordinator(mock_hass)
        assert result is None

    def test_returns_none_when_empty(self, mock_hass):
        mock_hass.data[DOMAIN] = {}
        result = _get_coordinator(mock_hass)
        assert result is None

    def test_returns_none_when_wrong_type(self, mock_hass):
        mock_hass.data[DOMAIN] = {"entry1": "not a coordinator"}
        result = _get_coordinator(mock_hass)
        assert result is None


class TestAsyncSetupServices:
    """Tests for service registration."""

    @pytest.mark.asyncio
    async def test_registers_all_services(self, mock_hass):
        await async_setup_services(mock_hass)

        registered = [
            call.args[1] for call in mock_hass.services.async_register.call_args_list
        ]
        assert SERVICE_TOGGLE_HOUR in registered
        assert SERVICE_SET_HOUR_ACTION in registered
        assert SERVICE_SET_BLOCKED_CHARGING_HOURS in registered
        assert SERVICE_SET_BLOCKED_DISCHARGING_HOURS in registered
        assert SERVICE_SET_FIXED_PLAN_HOUR in registered
        assert SERVICE_SET_FIXED_PLAN_NAME in registered
        assert SERVICE_ADD_FIXED_PLAN in registered
        assert SERVICE_REMOVE_FIXED_PLAN in registered
        assert SERVICE_CALCULATE_SCHEDULE in registered
        assert SERVICE_CLEAR_SCHEDULE in registered

    @pytest.mark.asyncio
    async def test_registers_in_correct_domain(self, mock_hass):
        await async_setup_services(mock_hass)

        for call in mock_hass.services.async_register.call_args_list:
            assert call.args[0] == DOMAIN


class TestAsyncUnloadServices:
    """Tests for service unregistration."""

    @pytest.mark.asyncio
    async def test_removes_all_services(self, mock_hass):
        await async_unload_services(mock_hass)

        removed = [
            call.args[1] for call in mock_hass.services.async_remove.call_args_list
        ]
        assert SERVICE_TOGGLE_HOUR in removed
        assert SERVICE_CLEAR_SCHEDULE in removed
        assert "set_slot_action" in removed
        assert len(removed) == 11


class TestServiceHandlers:
    """Tests for individual service handler logic via the coordinator."""

    @pytest.mark.asyncio
    async def test_toggle_hour_handler(self, mock_hass, coordinator):
        mock_hass.data[DOMAIN] = {"entry1": coordinator}
        await async_setup_services(mock_hass)

        # Get the registered handler for toggle_hour
        handler = None
        for call in mock_hass.services.async_register.call_args_list:
            if call.args[1] == SERVICE_TOGGLE_HOUR:
                handler = call.args[2]
                break

        assert handler is not None

        # Create mock service call (date defaults to today via coordinator)
        service_call = MagicMock()
        service_call.data = {"hour": 5, "date": "2026-05-02"}

        await handler(service_call)

        assert utc_slot("2026-05-02", 5) in coordinator.charge_hours

    @pytest.mark.asyncio
    async def test_set_hour_action_handler(self, mock_hass, coordinator):
        mock_hass.data[DOMAIN] = {"entry1": coordinator}
        await async_setup_services(mock_hass)

        handler = None
        for call in mock_hass.services.async_register.call_args_list:
            if call.args[1] == SERVICE_SET_HOUR_ACTION:
                handler = call.args[2]
                break

        service_call = MagicMock()
        service_call.data = {"hour": 10, "action": ACTION_DISCHARGE, "date": "2026-05-02"}

        await handler(service_call)

        assert utc_slot("2026-05-02", 10) in coordinator.discharge_hours

    @pytest.mark.asyncio
    async def test_set_hour_action_pv_charge_handler(self, mock_hass, coordinator):
        mock_hass.data[DOMAIN] = {"entry1": coordinator}
        await async_setup_services(mock_hass)

        handler = None
        for call in mock_hass.services.async_register.call_args_list:
            if call.args[1] == SERVICE_SET_HOUR_ACTION:
                handler = call.args[2]
                break

        service_call = MagicMock()
        service_call.data = {"hour": 12, "action": ACTION_PV_CHARGE, "date": "2026-05-02"}

        await handler(service_call)

        assert utc_slot("2026-05-02", 12) in coordinator.pv_charge_hours

    @pytest.mark.asyncio
    async def test_clear_schedule_handler(self, mock_hass, coordinator):
        mock_hass.data[DOMAIN] = {"entry1": coordinator}
        coordinator._charge_hours = [utc_slot("2026-05-02", 1), utc_slot("2026-05-02", 2)]
        coordinator._discharge_hours = [utc_slot("2026-05-02", 20)]

        await async_setup_services(mock_hass)

        handler = None
        for call in mock_hass.services.async_register.call_args_list:
            if call.args[1] == SERVICE_CLEAR_SCHEDULE:
                handler = call.args[2]
                break

        service_call = MagicMock()
        await handler(service_call)

        assert coordinator.charge_hours == []
        assert coordinator.discharge_hours == []

    @pytest.mark.asyncio
    async def test_set_blocked_charging_hours_handler(self, mock_hass, coordinator):
        mock_hass.data[DOMAIN] = {"entry1": coordinator}
        await async_setup_services(mock_hass)

        handler = None
        for call in mock_hass.services.async_register.call_args_list:
            if call.args[1] == SERVICE_SET_BLOCKED_CHARGING_HOURS:
                handler = call.args[2]
                break

        service_call = MagicMock()
        service_call.data = {"hours": [18, 19, 20]}
        await handler(service_call)

        assert coordinator.blocked_charging_hours == [18, 19, 20]


async def test_schedule_actions_report_missing_controller(controller_hass, caplog):
    """A service already dispatched when the controller unloads cannot edit the plan."""
    hass = controller_hass
    await async_setup_services(hass)
    message = "No Victron Charge Control instance found"
    for action, data in (
        ("toggle_hour", {"hour": 5}),
        ("set_hour_action", {"hour": 0, "action": "charge"}),
        ("set_blocked_charging_hours", {"hours": [23]}),
        ("set_blocked_discharging_hours", {"hours": [0]}),
        ("set_fixed_plan_hour", {"plan": 1, "hour": 23, "action": "discharge"}),
        ("set_fixed_plan_name", {"plan": 1, "name": "Weekend"}),
        ("add_fixed_plan", {}),
        ("remove_fixed_plan", {"plan": 1}),
        ("calculate_schedule", {}),
        ("clear_schedule", {}),
    ):
        caplog.clear()
        await hass.services.async_call(DOMAIN, action, data, blocking=True)
        assert message in caplog.messages, action
    with pytest.raises(ServiceValidationError, match=message):
        await hass.services.async_call(DOMAIN, "set_slot_action", {
            "start_time": "2026-10-25T01:00:00+00:00", "action": "charge",
        }, blocking=True)
