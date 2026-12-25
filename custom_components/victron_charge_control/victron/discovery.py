"""Validate SSDP address hints before contacting a GX."""

import re
from ipaddress import ip_address
from urllib.parse import urlsplit

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.service_info.ssdp import SsdpServiceInfo

from .client import IdentityError, UnsupportedFirmware, check_identity
from .trust import AuthenticationError, TrustError


def valid_host(host: str) -> bool:
    """Require a bare hostname or IP address without credentials or URL delimiters."""
    try:
        ip_address(host)
    except ValueError:
        return len(host) <= 253 and all(
            re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", label)
            for label in host.removesuffix(".").split(".")
        )
    return "%" not in host


def discovered_host(info: SsdpServiceInfo) -> str | None:
    """Require a Victron MQTT advertisement and a usable location."""
    if info.upnp.get("manufacturer") != "Victron Energy" or not any(
        info.upnp.get(key) == "1" for key in ("X_MqttOnLan", "X_MqttTokenPairing")
    ):
        return None
    try:
        location = urlsplit(info.ssdp_location or "")
        host = location.hostname
    except ValueError:
        return None
    if location.scheme not in ("http", "https") or location.username is not None:
        return None
    return host if host and valid_host(host) else None


async def watch_addresses(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Track moves since HA suppresses SSDP flows for a configured singleton."""
    if (
        "ssdp" not in hass.config.components
        or entry.data["security"] == "plaintext"
        or not entry.data.get("mqtt_pin")
    ):
        return
    from homeassistant.components import ssdp

    def configuration():
        """Learning an additional runtime guard does not change the connection."""
        return {
            key: value for key, value in entry.data.items()
            if key not in ("runtime_guards", "gx_control_initialized", "previous_mode")
        }

    original = configuration()
    checking: set[str] = set()
    cached: set[str] = set()
    registering = True

    async def verify(host: str, *, reload: bool) -> None:
        """Only send credentials on the pinned socket and verify the bound ID."""
        candidate = {**original, "host": host}
        try:
            await check_identity(candidate)
        except (
            AuthenticationError,
            TrustError,
            IdentityError,
            UnsupportedFirmware,
            ConnectionError,
        ):
            return
        finally:
            checking.discard(host)
        if configuration() == original:
            hass.config_entries.async_update_entry(entry, data={**entry.data, "host": host})
            if reload:
                hass.config_entries.async_schedule_reload(entry.entry_id)

    @callback
    def discovered(info: SsdpServiceInfo, change: ssdp.SsdpChange) -> None:
        if (
            change is ssdp.SsdpChange.BYEBYE
            or configuration() != original
            or info.upnp.get("X_VrmPortalId") not in (None, original["installation_id"])
            or not (host := discovered_host(info))
            or host == entry.data["host"]
            or host in checking
        ):
            return
        if registering:
            cached.add(host)
            return
        checking.add(host)
        entry.async_create_background_task(hass, verify(host, reload=True), "Verify GX address")

    # The scanner replays the current cache during registration. Check it
    # before opening the persistent session in case the old address is gone.
    entry.async_on_unload(await ssdp.async_register_callback(hass, discovered))
    while cached:
        await verify(cached.pop(), reload=False)
        if configuration() != original:
            original = configuration()
            break
    registering = False
