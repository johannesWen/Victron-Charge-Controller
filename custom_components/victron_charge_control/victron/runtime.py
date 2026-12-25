"""Home Assistant lifecycle and actions for a bound GX."""

from dataclasses import asdict
from datetime import timedelta
import logging
from pathlib import Path

import voluptuous as vol
from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers.storage import Store

from ..const import (
    CONF_SAFETY_STARTUP_GRACE_SECONDS, DEFAULT_SAFETY_STARTUP_GRACE_SECONDS,
    DOMAIN, MODE_MANUAL, MODE_OFF,
)
from .client import GXClient
from .control import Control
from .metrics import RUNTIME_GUARD_PATHS, Reading

_LOGGER = logging.getLogger(__name__)


class GXRuntime:
    """Keep control on the HA event loop and own both channels until cleanup ends."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self._client = GXClient(
            entry.data, on_report=self._report, on_auth_failed=lambda: entry.async_start_reauth(hass)
        )
        self._store = Store(hass, 1, f"{DOMAIN}.gx_control.{entry.entry_id}", atomic_writes=True)
        binding = entry.data.get("binding", {})
        self._target = {
            "installation_id": entry.data["installation_id"],
            "settings": binding.get("settings"),
            "hub4": binding.get("hub4"),
        }
        self.control: Control | None = None
        self._stopping = False
        self._cancel_timer = None

    @property
    def status(self):
        return self._client.status

    @property
    def snapshot(self):
        return self._client.snapshot

    async def _save(self, state: dict) -> None:
        record = {"target": self._target, "state": state}
        await self._store.async_save(record)
        # Store can log an I/O failure without raising. A separate reader also
        # avoids treating the final-write buffer during shutdown as durable.
        if await Store(self.hass, 1, self._store.key).async_load() != record:
            raise OSError("GX control record was not persisted")

    async def _load(self) -> dict | None:
        try:
            if "gx_control_initialized" not in self.entry.data:
                # A missing file can mean lost obligations after first use.
                if not await self.hass.async_add_executor_job(Path(self._store.path).exists):
                    await self._save({})
                self.hass.config_entries.async_update_entry(
                    self.entry, data={**self.entry.data, "gx_control_initialized": True},
                )
            record = await self._store.async_load()
            if isinstance(record, dict) and record.keys() == {"target", "state"}:
                if record["state"] == {} or record["target"] == self._target:
                    return record["state"]
        except Exception:
            _LOGGER.exception("Cannot restore GX control state")
        return None

    def _report(self, path: str, _reading: Reading) -> None:
        if self.control:
            self.control.tick()
        # Only path support survives reload, never a previous session's value.
        if (
            path not in RUNTIME_GUARD_PATHS
            or self.entry.data.get("installation_id") != self._target["installation_id"]
        ):
            return
        known = self.entry.data.get("runtime_guards", ())
        if path not in known:
            self.hass.config_entries.async_update_entry(
                self.entry, data={**self.entry.data, "runtime_guards": sorted((*known, path))}
            )

    async def start(self) -> None:
        hass = self.hass
        self.entry.async_on_unload(self.stop)
        state = await self._load()
        try:
            await self._client.start()
        finally:
            # Show pending stops during setup retries, even while the GX is offline.
            self.control = Control(
                self._client, state, self._save, self._notify,
                grace=self.entry.options.get(
                    CONF_SAFETY_STARTUP_GRACE_SECONDS, DEFAULT_SAFETY_STARTUP_GRACE_SECONDS,
                ),
            )
            if state != {} and self.status is None:
                self.control.tick()
        # Leave restored cleanup to the first report or timer after setup.
        if self.control.cleanup:
            self._notify()
        else:
            self.control.tick()
        self._cancel_timer = async_track_time_interval(hass, self._tick, timedelta(milliseconds=100))
        self.entry.async_on_unload(hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, self.stop))
        async_register_admin_service(
            hass, DOMAIN, "set_gx_mode", self._set_mode,
            vol.Schema({vol.Required("mode"): vol.In((MODE_OFF, MODE_MANUAL))}),
        )
        async_register_admin_service(
            hass, DOMAIN, "gx_control_status", self._status, supports_response=SupportsResponse.ONLY,
        )

    @callback
    def _tick(self, _now) -> None:
        self.control.tick()

    def _notify(self) -> None:
        control = self.control
        notification_id = f"{DOMAIN}_gx_{self.entry.entry_id}"
        issue_id = f"gx_conflict_{self.entry.entry_id}"
        if control.conflict:
            ir.async_create_issue(
                self.hass, DOMAIN, issue_id,
                config_entry_id=self.entry.entry_id,
                is_fixable=False, is_persistent=True, severity=ir.IssueSeverity.ERROR,
                translation_key="gx_conflict",
                translation_placeholders={"installation": self._target["installation_id"]},
            )
        elif not control.latched:
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)

        lines = []
        if control.latched:
            lines.append(
                f"GX control stopped in {control.previous_mode or 'unknown mode'} "
                f"and is now Off. {control.reason}."
            )
        if control.blocker and control.blocker != control.reason:
            lines.append(f"Control blocked by {control.blocker}.")
        if control.latched or control.cleanup:
            lines.append(
                f"Pending cleanup for {', '.join(control.cleanup)}." if control.cleanup
                else "No cleanup targets are recorded."
            )
        if control.latched:
            lines.append(
                "After resolving the fault, open Victron Charge Control options to release "
                "the safety stop. Select a mode separately to resume."
            )
        lines.extend(f"{role} — {detail}" for role, detail in control.warnings.items())
        if lines:
            persistent_notification.async_create(
                self.hass, "\n\n".join(lines), "Victron Charge Control", notification_id
            )
        else:
            persistent_notification.async_dismiss(self.hass, notification_id)

    async def _set_mode(self, call: ServiceCall) -> None:
        mode = call.data["mode"]
        accepted = self.control.select(mode)
        await self.control.flush()
        if not accepted or self.control.mode != mode:
            raise ServiceValidationError(
                self.control.reason or self.control.blocker or "GX control cannot start during cleanup"
            )

    async def _status(self, _call: ServiceCall) -> dict:
        control = self.control
        return {
            "mode": control.mode,
            "latched": control.latched,
            "conflict": control.conflict,
            "reason": control.reason,
            "previous_mode": control.previous_mode,
            "cleanup": list(control.cleanup),
            "blocker": control.blocker,
            "warnings": control.warnings.copy(),
            "commands": {key: asdict(value) for key, value in control.commands.latest.items()},
        }

    async def stop(self, _event=None) -> None:
        if self._stopping:
            return
        self._stopping = True
        try:
            if self._cancel_timer:
                self.hass.services.async_remove(DOMAIN, "set_gx_mode")
                self.hass.services.async_remove(DOMAIN, "gx_control_status")
                self._cancel_timer()
                await self.control.shutdown()
        finally:
            await self._client.stop()
