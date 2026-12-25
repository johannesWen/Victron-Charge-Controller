"""Deliberate upgrade and resume via Home Assistant Repairs."""

import voluptuous as vol
from homeassistant.components.repairs import FlowType, RepairsFlow
from homeassistant.config_entries import SOURCE_RECONFIGURE
from homeassistant.exceptions import ServiceValidationError

from .const import DOMAIN, MODE_FORCE_CHARGE, MODE_FORCE_DISCHARGE, MODE_OFF
from .migration import async_review


async def async_create_fix_flow(hass, issue_id, data):
    if issue_id.startswith("gx_resume_"):
        return ResumeRepair()
    return MigrationRepair()


class MigrationRepair(RepairsFlow):
    """Keep the original issue open while the reconfiguration wizard runs."""

    async def async_step_init(self, user_input=None):
        self.entry = self.hass.config_entries.async_get_known_entry(self.data["entry_id"])
        self.checkpoint = self.entry.data.get("pending_gx")
        coordinator = self.hass.data[DOMAIN].get(self.entry.entry_id)
        if not coordinator or not coordinator.schedule_ready:
            return self.async_abort(reason="unavailable")
        self.entity = coordinator.legacy_release_entity
        if self.entity and self.checkpoint:
            return await self.async_step_review()
        return await self.async_step_connect()

    async def async_step_connect(self, user_input=None):
        if not self.entry.data.get("migration_pending"):
            return self.async_abort(reason="already_configured")
        if user_input is not None:
            flow = await self.hass.config_entries.flow.async_init(
                DOMAIN, context={"entry_id": self.entry.entry_id, "source": SOURCE_RECONFIGURE},
            )
            if flow["type"] == "abort":
                return self.async_abort(reason="setup_in_progress")
            return self.async_abort(
                reason="continue_setup", next_flow=(FlowType.CONFIG_FLOW, flow["flow_id"]),
            )
        return self.async_show_form(
            step_id="connect", data_schema=vol.Schema({}),
            description_placeholders={
                "mode": self.entry.data.get("previous_mode", MODE_OFF), "entity": self.entity or "—",
            },
        )

    async def async_step_review(self, user_input=None):
        errors = {}
        if user_input is not None:
            checks = [user_input[key] for key in ("installation", "ram", "owed")]
            if not (all(checks) and not user_input["resolved"] or user_input["resolved"] and not any(checks)):
                errors["base"] = "choose_resolution"
            else:
                error = await async_review(
                    self.hass, self.entry, self.checkpoint, self.entity, owned=all(checks),
                )
                if error == "setup_required":
                    return await self.async_step_connect({})
                if error is None:
                    return self.async_create_entry(data={})
                errors["base"] = error
        data = self.checkpoint["data"]
        return self.async_show_form(
            step_id="review", errors=errors,
            data_schema=vol.Schema({
                vol.Required(key, default=False): bool for key in ("resolved", "installation", "ram", "owed")
            }),
            description_placeholders={
                "entity": self.entity, "installation": data["installation_id"],
                "hub4": data["binding"]["hub4"],
            },
        )


class ResumeRepair(RepairsFlow):
    """Offer explicit activation after reviewing the newly connected GX."""

    async def async_step_init(self, user_input=None):
        self.entry = self.hass.config_entries.async_get_known_entry(self.data["entry_id"])
        self.mode = self.entry.data.get("previous_mode")
        self.coordinator = self.hass.data[DOMAIN].get(self.entry.entry_id)
        return await self.async_step_resume()

    def _current(self):
        return (
            self.coordinator and self.mode and self.mode != MODE_OFF
            and self.hass.data[DOMAIN].get(self.entry.entry_id) is self.coordinator
            and self.entry.data.get("previous_mode") == self.mode
        )

    async def async_step_resume(self, user_input=None):
        if not self._current():
            return self.async_abort(reason="unavailable")
        if user_input is not None:
            if not user_input["resume"]:
                # Keep the Off restore guard until an active mode is actually chosen.
                self.hass.config_entries.async_update_entry(
                    self.entry, data={**self.entry.data, "previous_mode": MODE_OFF},
                )
                return self.async_create_entry(data={})
            if self.mode in (MODE_FORCE_CHARGE, MODE_FORCE_DISCHARGE):
                return await self.async_step_confirm_force()
            return await self._resume()
        runtime = self.entry.runtime_data
        control = runtime.control
        status = runtime.status
        soc = status.readings["soc"].value if status else None
        return self.async_show_form(
            step_id="resume", data_schema=vol.Schema({vol.Required("resume", default=False): bool}),
            description_placeholders={
                "mode": self.mode, "installation": self.entry.data["installation_id"],
                "soc": str(soc) if soc is not None else "—",
                "blocker": control.reason or control.blocker or ", ".join(control.cleanup) or "—",
            },
        )

    async def async_step_confirm_force(self, user_input=None):
        if user_input and user_input["confirm"]:
            return await self._resume()
        return self.async_show_form(
            step_id="confirm_force", data_schema=vol.Schema({vol.Required("confirm", default=False): bool}),
            description_placeholders={"mode": self.mode},
        )

    async def _resume(self):
        if not self._current():
            return self.async_abort(reason="unavailable")
        try:
            await self.coordinator.async_set_mode(self.mode, resume=True)
        except ServiceValidationError:
            return self.async_abort(reason="unavailable")
        return self.async_create_entry(data={})
