"""Home Assistant lifecycle and actions for a bound GX."""

from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
import logging
from pathlib import Path
from time import monotonic
from typing import TYPE_CHECKING
from uuid import uuid4

import voluptuous as vol
from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse, callback, valid_entity_id
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers.storage import Store

from ..const import (
    CONF_SAFETY_STARTUP_GRACE_SECONDS, DEFAULT_SAFETY_STARTUP_GRACE_SECONDS,
    CONF_EPEX_SPOT_ENTITY, CONTROL_MODES, DOMAIN, MODE_OFF, RAM_REFRESH_SECONDS,
    MODE_FORCE_CHARGE, MODE_FORCE_DISCHARGE, STORAGE_KEY_PREFIX, STORAGE_VERSION,
)
from ..persistence import ScheduleStore
from . import is_direct_operator, is_gx_entry
from .client import GXClient
from .control import Control, can_retire_state, saved_safety_status
from .status import gx_status
from .metrics import ROLES, RUNTIME_GUARD_PATHS, Reading, valid_instance

if TYPE_CHECKING:
    from ..coordinator import VictronChargeControlCoordinator

_LOGGER = logging.getLogger(__name__)


def _control_store(hass: HomeAssistant, entry: ConfigEntry) -> Store:
    key = f"{DOMAIN}.gx_control.{entry.entry_id}"
    if epoch := entry.data.get("gx_control_epoch"):
        key += f".{epoch}"
    return Store(hass, 1, key, atomic_writes=True)


def control_target(data) -> dict:
    binding = data.get("binding", {})
    return {
        "installation_id": data.get("installation_id"),
        "settings": binding.get("settings"),
        "hub4": binding.get("hub4"),
    }


async def _read_control_state(store: Store, target: dict) -> dict | None:
    record = await store.async_load()
    if isinstance(record, dict) and record.keys() == {"target", "state"}:
        if record["state"] == {} or record["target"] == target:
            return record["state"]
    return None


async def offline_status(hass: HomeAssistant, entry: ConfigEntry) -> dict | None:
    """Read only the safety record for this binding and storage epoch."""
    data = entry.data
    if not is_gx_entry(entry) or data.get("migration_pending"):
        return None
    try:
        state = await _read_control_state(_control_store(hass, entry), control_target(data))
    except Exception:
        return None
    if entry.data is not data or not (safety := saved_safety_status(state)):
        return None
    return {
        **safety,
        "connected": False,
        "channels": {"hub": False, "observer": False},
        "mode": MODE_OFF,
        "measured": dict.fromkeys(("soc", "grid_power", "battery_power")),
    }


async def _review_offline_schedule(hass: HomeAssistant, entry: ConfigEntry, original, resolved: bool) -> bool:
    """Check for a release saved before the old GX could adopt it."""
    async with entry.setup_lock:
        if entry.data is not original or hass.data.get(DOMAIN, {}).get(entry.entry_id):
            return False
        store = ScheduleStore(
            hass, STORAGE_VERSION, f"{STORAGE_KEY_PREFIX}.{entry.entry_id}", atomic_writes=True,
        )
        plan = await store.async_load() or {}
        if plan.get("discharge_release_entity"):
            return False  # Unscoped evidence must go through the migration Repair.
        if (hold := plan.get("migration_hold")) is None:
            return True
        if not resolved or hold != control_target(original):
            return False
        # The operator cleared this exact old override. Preserve all other
        # schedule fields and verify the removal before changing installations.
        del plan["migration_hold"]
        await store.async_save(plan)
        return await store.async_load() == plan


async def prepare_replacement(hass: HomeAssistant, entry: ConfigEntry, new_data: dict, *, resolved: bool) -> bool:
    """Check the original GX even if unavailable. Keep its file intact on interruption."""
    original = entry.data
    target = control_target(original)
    if target == control_target(new_data):
        return True
    coordinator = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    if coordinator:
        if (
            coordinator.control_mode != MODE_OFF or not coordinator.schedule_ready
            or coordinator.legacy_release_entity or coordinator.migration_hold
        ):
            return False
        await entry.runtime_data.control.flush()
    try:
        record = await _control_store(hass, entry).async_load()
    except Exception:
        _LOGGER.error("Cannot verify old GX obligations")
        return False
    if record is None:
        if original.get("gx_control_initialized"):
            return False
    elif (
        not isinstance(record, dict) or record.keys() != {"target", "state"}
        or record["target"] != target or not can_retire_state(record["state"], resolved)
    ):
        return False

    if coordinator is None:
        try:
            if not await _review_offline_schedule(hass, entry, original, resolved):
                return False
        except Exception:
            _LOGGER.error("Cannot verify old GX schedule")
            return False

    # A mode change or reload can overlap the disk read. Freeze the old
    # controller synchronously before the flow switches the entry mapping.
    if entry.data is not original or hass.data.get(DOMAIN, {}).get(entry.entry_id) is not coordinator:
        return False
    if coordinator and (
        coordinator.control_mode != MODE_OFF or not entry.runtime_data.control.retire(resolved)
    ):
        return False
    new_data["gx_control_epoch"] = uuid4().hex
    new_data.pop("gx_control_initialized", None)
    return True


class GXRuntime:
    """Keep control on the HA event loop and own both channels until cleanup ends."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.migration_pending = not is_gx_entry(entry) or bool(entry.data.get("migration_pending"))
        self._client = GXClient(
            entry.data, on_report=self._report, on_replay=self._replay,
            on_auth_failed=lambda: entry.async_start_reauth(hass),
        )
        self.last_communication: datetime | None = None
        self.battery_power_configured = False
        self._reports = self._invalid_reports = 0
        self.report_observer: Callable[[str, Reading], None] | None = None
        self._store = _control_store(hass, entry)
        binding = entry.data.get("binding", {})
        self._target = control_target(entry.data)
        source = entry.data.get(CONF_EPEX_SPOT_ENTITY)
        self.configured = (
            not self.migration_pending
            and isinstance(source, str) and source.startswith("sensor.") and valid_entity_id(source)
            and all(valid_instance(binding.get(key)) for key in ("settings", "hub4"))
        )
        self.coordinator: VictronChargeControlCoordinator | None = None
        # GX synchronizes before the HA platforms restore their SOC limits.
        self._startup_soc: list[tuple[str, str, Reading]] = []
        self._minimum_path = ROLES["minimum_soc"].path.format(binding.get("settings"))
        self._ready = False
        self._next_update = 0.0
        self._generation: str | None = None
        self._pending_reports = False
        self._next_publish = 0.0
        self.control: Control | None = None
        self._stopping = False
        self._cancel_timer = None

    @property
    def status(self):
        return self._client.status

    @property
    def identity(self):
        return self._client.identity

    @property
    def last_error(self) -> str | None:
        return self._client.last_error

    @property
    def counters(self) -> dict[str, int]:
        return {**self._client.counters, "reports": self._reports, "invalid_reports": self._invalid_reports}

    @property
    def channels(self) -> dict[str, bool]:
        return self._client.channels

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
            return await _read_control_state(self._store, self._target)
        except Exception:
            _LOGGER.error("Cannot restore GX control state")
        return None

    async def adopt_hold(self, target: dict) -> bool:
        """Never transfer a reviewed release to a different GX or actuator."""
        return target == self._target and await self.control.adopt_hold()

    def _replay(self, reports: Sequence[tuple[str, Reading]]) -> None:
        if self.coordinator:
            self.coordinator.gx_replay_soc(
                (path, reading) for path, reading in reports if path in (ROLES["soc"].path, self._minimum_path)
            )

    def _report(self, path: str, reading: Reading) -> None:
        self._reports += 1
        if path == ROLES["battery_power"].path:
            # Remember source support across reconnects, never the reading.
            self.battery_power_configured = True
        if reading.state in ("valid", "inactive"):
            self.last_communication = datetime.now(UTC) - timedelta(seconds=monotonic() - reading.received_at)
        else:
            self._invalid_reports += 1
        if self.coordinator:
            self.coordinator.gx_report(path, reading)
            self._pending_reports = True
        elif not self._ready and self.configured and path in (ROLES["soc"].path, self._minimum_path):
            if generation := self._client.generation:
                self._startup_soc.append((generation, path, reading))
        if self._ready:
            self.control.tick()
        if self.report_observer:
            self.report_observer(path, reading)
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
        if self.migration_pending:
            # Offline restoration has neither a live transport nor any authority
            # to load, persist or discharge GX cleanup obligations.
            self.control = Control(self._client, {}, self._save, self._notify, configured=False)
            self._register_services()
            return
        state = await self._load()
        started = False
        try:
            await self._client.start()
            started = True
        finally:
            # Show pending stops during setup retries, even while the GX is offline.
            self.control = Control(
                self._client, state, self._save, self._notify,
                configured=self.configured, restoring=self.configured and started,
                grace=self.entry.options.get(
                    CONF_SAFETY_STARTUP_GRACE_SECONDS, DEFAULT_SAFETY_STARTUP_GRACE_SECONDS,
                ),
            )
            if state != {} and self.status is None:
                self.control.tick()
        # Leave restored cleanup to the first report or timer after setup.
        if not self.configured:
            self._ready = True
            self.control.tick()
        elif self.control.cleanup:
            self._notify()
        self._cancel_timer = async_track_time_interval(hass, self._tick, timedelta(milliseconds=100))
        self._register_services()

    def _register_services(self) -> None:
        hass = self.hass
        self.entry.async_on_unload(hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, self.stop))
        async_register_admin_service(
            hass, DOMAIN, "set_gx_mode", self._set_mode,
            vol.Schema({vol.Required("mode"): vol.In(CONTROL_MODES)}),
        )
        async_register_admin_service(
            hass, DOMAIN, "release_gx_stop", self._recover,
            vol.Schema({vol.Required("stop_id"): str}),
        )
        async_register_admin_service(
            hass, DOMAIN, "resume_gx_mode", self._recover,
            vol.Schema({
                vol.Required("mode"): vol.In([mode for mode in CONTROL_MODES if mode != MODE_OFF]),
                vol.Optional("confirm_force", default=False): bool,
            }),
        )
        async_register_admin_service(
            hass, DOMAIN, "gx_control_status", self._status, supports_response=SupportsResponse.ONLY,
        )

    def attach(self, coordinator: "VictronChargeControlCoordinator") -> None:
        """Restore Idle and grid limits before even the first cleanup attempt."""
        self.control.set_limits(
            coordinator.idle_setpoint, coordinator.min_grid_setpoint, coordinator.max_grid_setpoint,
        )
        self.coordinator = coordinator
        if self.migration_pending:
            return
        generation = self._client.generation
        coordinator.gx_replay_soc(
            (path, reading) for session, path, reading in self._startup_soc if session == generation
        )
        self._startup_soc.clear()
        self._ready = True
        self.control.tick()

    @callback
    def _tick(self, _now) -> None:
        if not self._ready:
            return
        if self.coordinator:
            generation = self._client.generation
            if (now := monotonic()) >= self._next_update:
                self._next_update = now + RAM_REFRESH_SECONDS
                self.coordinator.gx_tick()
                self._pending_reports = False
            elif generation != self._generation or (self._pending_reports and now >= self._next_publish):
                # Coalesce report bursts while Off, but publish channel loss immediately.
                self._next_publish = now + 1
                self._pending_reports = False
                self.coordinator.async_update_listeners()
            self._generation = generation
        self.control.tick()

    def _notify(self) -> None:
        if self.coordinator:
            self.coordinator.gx_notify()
        control = self.control
        notification_id = f"{DOMAIN}_gx_{self.entry.entry_id}"
        issue_id = f"gx_conflict_{self.entry.entry_id}"
        if control.conflict:
            ir.async_create_issue(
                self.hass, DOMAIN, issue_id,
                config_entry_id=self.entry.entry_id,
                is_fixable=False, is_persistent=True, severity=ir.IssueSeverity.ERROR,
                translation_key="gx_conflict",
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
        if self.coordinator is None or self._stopping:
            if mode != MODE_OFF:
                raise ServiceValidationError("Complete GX setup before selecting an active mode")
            return
        await self.coordinator.async_set_mode(mode, context=call.context)

    async def release_stop(self, stop_id: str) -> str | None:
        """Recheck the reviewed event after each wait, including the durable release."""
        control = self.control
        await control.flush()
        if (
            self._stopping or self.migration_pending or self.entry.runtime_data is not self
            or not control.latched or control.stop_id != stop_id
        ):
            return "stop_changed"
        if not control.release():
            return "release_blocked"
        await control.flush()
        if control.latched or self._stopping or self.entry.runtime_data is not self:
            return "stop_changed"
        return None

    async def _recover(self, call: ServiceCall) -> None:
        if not await is_direct_operator(self.hass, call.context):
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="direct_operator")
        if call.service == "release_gx_stop":
            if error := await self.release_stop(call.data["stop_id"]):
                raise ServiceValidationError(translation_domain=DOMAIN, translation_key=error)
            return
        if self.migration_pending or self.coordinator is None or self._stopping:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="resume_blocked")
        mode = call.data["mode"]
        if mode in (MODE_FORCE_CHARGE, MODE_FORCE_DISCHARGE) and not call.data["confirm_force"]:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="confirm_force")
        await self.coordinator.async_set_mode(mode, resume=True)

    async def _status(self, _call: ServiceCall) -> dict:
        return gx_status(self, admin=True)

    async def stop(self, _event=None) -> None:
        if self._stopping:
            return
        self._stopping = True
        self.coordinator = None
        try:
            if self._cancel_timer or self.migration_pending:
                self.hass.services.async_remove(DOMAIN, "set_gx_mode")
                self.hass.services.async_remove(DOMAIN, "release_gx_stop")
                self.hass.services.async_remove(DOMAIN, "resume_gx_mode")
                self.hass.services.async_remove(DOMAIN, "gx_control_status")
            if self._cancel_timer:
                self._cancel_timer()
                if self._ready:
                    await self.control.shutdown()
        finally:
            await self._client.stop()
