"""Deliberate upgrade and resume via Home Assistant Repairs."""

import voluptuous as vol
from homeassistant.components.repairs import FlowType, RepairsFlow
from homeassistant.config_entries import SOURCE_RECONFIGURE

from homeassistant.exceptions import ServiceValidationError

from .const import DOMAIN, MODE_FORCE_CHARGE, MODE_FORCE_DISCHARGE
from .migration import consume_resume


async def async_create_fix_flow(hass, issue_id, data):
    if issue_id.startswith("gx_resume_"):
        return ResumeRepair()
    return MigrationRepair()


class MigrationRepair(RepairsFlow):
    """Keep the original issue open while the reconfiguration wizard runs."""

    async def async_step_init(self, user_input=None):
        return await self.async_step_connect()

    async def async_step_connect(self, user_input=None):
        entry = self.hass.config_entries.async_get_known_entry(self.data["entry_id"])
        if not entry.data.get("migration_pending"):
            return self.async_abort(reason="already_configured")
        if user_input is not None:
            flow = await self.hass.config_entries.flow.async_init(
                DOMAIN, context={"entry_id": entry.entry_id, "source": SOURCE_RECONFIGURE},
            )
            if flow["type"] == "abort":
                return self.async_abort(reason="setup_in_progress")
            return self.async_abort(
                reason="continue_setup", next_flow=(FlowType.CONFIG_FLOW, flow["flow_id"]),
            )
        return self.async_show_form(
            step_id="connect", data_schema=vol.Schema({}),
            description_placeholders={"mode": entry.data.get("previous_mode", "off")},
        )


class ResumeRepair(RepairsFlow):
    """Offer explicit activation after reviewing the newly connected GX."""

    async def async_step_init(self, user_input=None):
        self.entry = self.hass.config_entries.async_get_known_entry(self.data["entry_id"])
        self.mode = self.entry.data.get("previous_mode")
        return await self.async_step_resume()

    async def async_step_resume(self, user_input=None):
        if user_input is not None:
            if not user_input["resume"]:
                consume_resume(self.hass, self.entry)
                return self.async_create_entry(data={})
            if self.mode in (MODE_FORCE_CHARGE, MODE_FORCE_DISCHARGE):
                return await self.async_step_confirm_force()
            return await self._resume()
        return self.async_show_form(
            step_id="resume", data_schema=vol.Schema({vol.Required("resume", default=False): bool}),
            description_placeholders={"mode": self.mode},
        )

    async def async_step_confirm_force(self, user_input=None):
        if user_input and user_input["confirm"]:
            return await self._resume()
        return self.async_show_form(
            step_id="confirm_force", data_schema=vol.Schema({vol.Required("confirm", default=False): bool}),
            description_placeholders={"mode": self.mode},
        )

    async def _resume(self):
        coordinator = self.hass.data[DOMAIN].get(self.entry.entry_id)
        if not coordinator or self.mode != self.entry.data.get("previous_mode"):
            return self.async_abort(reason="unavailable")
        try:
            await coordinator.async_set_mode(self.mode, resume=True)
        except ServiceValidationError:
            return self.async_abort(reason="unavailable")
        return self.async_create_entry(data={})
