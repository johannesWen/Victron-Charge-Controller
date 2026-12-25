"""Victron Charge Control integration for Home Assistant.

Automates Victron ESS battery charge/discharge based on EPEX Spot prices.
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path

from homeassistant.config_entries import ConfigEntry
from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryError, ConfigEntryNotReady
from homeassistant.helpers.typing import ConfigType

from .const import (
    CARD_FILE_NAME, CARD_REGISTERED_KEY, CARD_URL_PATH, DOMAIN,
    CONF_AC_GRID_SETPOINT_ENTITY, CONF_REPLAN_TARIFFS, TARIFF_FORMULAS,
)
from .coordinator import VictronChargeControlCoordinator
from .services import async_setup_services, async_unload_services
from .tariffs import legacy_fixed_formula
from .websocket_api import async_register_commands
from .victron import is_gx_entry
from .victron.client import GXClient, IdentityError, UnsupportedFirmware
from .victron.discovery import watch_addresses
from .victron.metrics import RUNTIME_GUARD_PATHS, Reading
from .victron.trust import AuthenticationError, TrustError
from .writable_entities import writable_entity_conflicts

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [
    Platform.SENSOR,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SWITCH,
    Platform.BUTTON,
    Platform.TEXT,
]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the Victron Charge Control integration.

    Registers the bundled Lovelace card once per HA boot, independent of
    any config entry. This lets users add the card to a dashboard before
    they have completed the integration's config flow.
    """
    hass.data.setdefault(DOMAIN, {})
    async_register_commands(hass)
    await _async_register_card(hass)
    return True


def _get_card_url(card_path: Path) -> str | None:
    """Read the bundled card and derive its cache-busting URL in the executor."""
    if not card_path.is_file():
        _LOGGER.warning(
            "Bundled Lovelace card not found at %s; the card will not be "
            "auto-loaded. Build it with `npm run build` in the frontend/ "
            "directory. The integration itself remains functional.",
            card_path,
        )
        return None

    # Home Assistant serves static paths with a one-month ``Cache-Control:
    # public, max-age`` header and the card lives at a fixed, unversioned URL.
    # Desktop browsers revalidate (or get hard-refreshed during development),
    # but the Android/iOS companion apps keep a persistent WebView HTTP cache
    # that honors that max-age across app and HA restarts. Without a
    # cache-busting token they keep serving a stale build -- or a 404 cached
    # from a boot where the card was not yet registered -- so the card shows up
    # in the browser but is "not available" in the app.
    #
    # The cache-busting token is a short content hash of the shipped card
    # file, not the integration version: release candidates of the same
    # base version intentionally share one manifest version, so a
    # version-based token would serve a stale rc.0 card after updating to
    # rc.1 (and identical base versions across different builds generally
    # could not be told apart). A content hash changes the URL whenever
    # the shipped file changes and keeps it stable otherwise. The static
    # path itself stays unversioned because aiohttp routes on the path
    # and ignores the query string.
    try:
        digest = hashlib.sha256(card_path.read_bytes()).hexdigest()[:12]
        return f"{CARD_URL_PATH}?v={digest}"
    except OSError:
        _LOGGER.debug(
            "Could not hash the bundled card for cache-busting; "
            "serving the card at its unversioned URL.",
            exc_info=True,
        )
        return CARD_URL_PATH


async def _async_register_card(hass: HomeAssistant) -> None:
    """Register and auto-load the bundled Lovelace card.

    The card is built from ``frontend/`` at release time and shipped inside
    the integration directory under ``static/``. HACS installs it together
    with the Python code, so users do not need a separate Lovelace resource
    entry. Registration is idempotent and only runs once per HA boot.
    """
    if hass.data[DOMAIN].get(CARD_REGISTERED_KEY):
        return

    card_path = Path(__file__).parent / "static" / CARD_FILE_NAME
    card_url = await hass.async_add_executor_job(_get_card_url, card_path)
    if card_url is None:
        return

    # The frontend integration populates the URL manager used by
    # ``add_extra_js_url``. If it is not loaded (e.g. a user disabled it),
    # skip auto-loading the card rather than crashing setup.
    try:
        await hass.http.async_register_static_paths(
            [StaticPathConfig(CARD_URL_PATH, str(card_path), cache_headers=True)]
        )
        add_extra_js_url(hass, card_url)
    except KeyError:
        _LOGGER.warning(
            "Frontend integration is not loaded; the bundled Lovelace card "
            "will not be auto-loaded. Enable the frontend integration to use "
            "the card."
        )
        return
    hass.data[DOMAIN][CARD_REGISTERED_KEY] = True
    _LOGGER.info("Bundled Lovelace card registered at %s", card_url)


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Move fixed History tariffs into each direction's shared formula."""
    if entry.version != 1:
        return False
    if entry.minor_version < 2:
        data, options = dict(entry.data), dict(entry.options)
        for old_key, key in TARIFF_FORMULAS.items():
            fixed = legacy_fixed_formula(options.pop(old_key, None))
            if (data.get(key) or "").strip():
                continue
            if fixed is None:
                data.pop(key, None)
            else:
                data[key] = fixed
                data[CONF_REPLAN_TARIFFS] = True
        hass.config_entries.async_update_entry(entry, data=data, options=options, minor_version=2)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Victron Charge Control from a config entry."""
    if is_gx_entry(entry):
        await watch_addresses(hass, entry)
        installation_id = entry.data["installation_id"]

        def remember_guard(path: str, _reading: Reading) -> None:
            """Only path support survives reload, never a previous session's value."""
            if path not in RUNTIME_GUARD_PATHS or entry.data.get("installation_id") != installation_id:
                return
            known = entry.data.get("runtime_guards", ())
            if path not in known:
                hass.config_entries.async_update_entry(
                    entry, data={**entry.data, "runtime_guards": sorted((*known, path))}
                )

        client = GXClient(
            entry.data, on_report=remember_guard, on_auth_failed=lambda: entry.async_start_reauth(hass)
        )
        entry.async_on_unload(client.stop)
        try:
            await client.start()
        except (AuthenticationError, TrustError):
            raise ConfigEntryAuthFailed("Check GX credentials and TLS trust") from None
        except (IdentityError, UnsupportedFirmware):
            raise ConfigEntryError("Check the bound GX installation and Venus OS version") from None
        except ConnectionError:
            raise ConfigEntryNotReady("Cannot connect to GX") from None
        entry.runtime_data = client

        async def shutdown(_event):
            await client.stop()

        entry.async_on_unload(hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, shutdown))
        return True

    ram_entity = entry.data.get(CONF_AC_GRID_SETPOINT_ENTITY)
    conflicts = writable_entity_conflicts(entry.data)
    if (
        not isinstance(ram_entity, str)
        or not ram_entity.startswith("number.")
        or CONF_AC_GRID_SETPOINT_ENTITY in conflicts
    ):
        raise ConfigEntryError(
            "Reconfigure this integration and select a distinct AC grid setpoint "
            "(RAM) number entity. The existing AC power setpoint remains the "
            "permanent idle fallback; schedules and settings are preserved.",
            translation_domain=DOMAIN,
            translation_key="ram_setpoint_required",
        )
    if conflicts:
        raise ConfigEntryError(
            "Select separate entities for the grid setpoints, feed-in and discharge limits, "
            "and the GX minimum SOC reference.",
            translation_domain=DOMAIN,
            translation_key="writable_entity_conflict",
        )
    coordinator = VictronChargeControlCoordinator(hass, entry)

    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN][entry.entry_id] = coordinator
    async_register_commands(hass)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await coordinator.async_setup()

    # Register services once, when the first config entry is set up.
    # Count only config-entry keys (the card_registered flag also lives in
    # hass.data[DOMAIN] but is not a config entry).
    config_entry_count = sum(
        1
        for key in hass.data[DOMAIN]
        if key != CARD_REGISTERED_KEY
    )
    if config_entry_count == 1:
        await async_setup_services(hass)

    # Register the bundled card (idempotent: skips if already registered,
    # e.g. by ``async_setup`` for YAML setups or a previous config entry).
    await _async_register_card(hass)

    _LOGGER.info("Victron Charge Control loaded")
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    if is_gx_entry(entry):
        # HA awaits the registered stop callback on both failed setup and unload.
        return True

    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

    if unload_ok:
        coordinator: VictronChargeControlCoordinator = hass.data[DOMAIN].pop(
            entry.entry_id
        )
        await coordinator.async_shutdown()

        # Unregister services if no config entries are left (the
        # card_registered flag remains in hass.data[DOMAIN] for the
        # lifetime of the HA boot, so count only config-entry keys).
        config_entry_count = sum(
            1
            for key in hass.data[DOMAIN]
            if key != CARD_REGISTERED_KEY
        )
        if config_entry_count == 0:
            await async_unload_services(hass)

    return unload_ok
