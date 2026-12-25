"""Read-only GX setup.

Adapted from tomer-w/ha-victron-mqtt, custom_components/victron_mqtt/config_flow.py
at 763a71b3e6260b3c0da63de2c004ea3f50402271. Copyright Tomer (tomer-w) and contributors,
Apache License 2.0. Changed SSDP, default ports, validation, pairing and reauth
to bind one installation, verify separate TLS pins and never downgrade.
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import selector
from homeassistant.helpers.service_info.ssdp import SsdpServiceInfo

from ..const import DOMAIN
from .client import IdentityError, UnsupportedFirmware, check_identity
from .discovery import discovered_host, valid_host
from .trust import AuthenticationError, TrustError, pair, probe


class GXConfigFlow(ConfigFlow):
    """Offer the same GX connection choices after discovery or manual setup."""

    _gx: dict[str, Any]
    _entry: ConfigEntry | None = None
    _pending_pin: tuple[str, str]

    _host: str = ""
    _security: str = "pair"
    _expected: str | None = None
    _firmware: str

    async def async_step_ssdp(self, discovery_info: SsdpServiceInfo) -> ConfigFlowResult:
        """Treat SSDP as a hint only. MQTT must establish the actual identity."""
        if not (host := discovered_host(discovery_info)):
            return self.async_abort(reason="invalid_discovery")
        self._host = host
        self._expected = discovery_info.upnp.get("X_VrmPortalId")
        if discovery_info.upnp.get("X_MqttTokenPairing") != "1":
            self._security = "password"
        await self.async_set_unique_id(f"gx-{host}")
        self.context["title_placeholders"] = {"name": host}
        return await self.async_step_connect()

    @property
    def _saved(self):
        return self._entry.data if self._entry else {}

    async def async_step_reauth(self, entry_data) -> ConfigFlowResult:
        """Only reauthenticate the affected GX entry, with its current transport."""
        self._entry = self._get_reauth_entry()
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None, *, error=None) -> ConfigFlowResult:
        """Require user interaction before requesting new credentials."""
        if user_input is None:
            return self.async_show_form(
                step_id="reauth_confirm",
                errors={"base": error} if error else {},
                data_schema=vol.Schema({}),
                description_placeholders={"host": self._saved["host"]},
            )
        if self._saved["security"] == "plaintext":
            return await self.async_step_connect()
        return await self.async_step_connect(
            {key: self._saved[key] for key in ("host", "port", "security")}
        )

    async def _connection_error(self, reason: str) -> ConfigFlowResult:
        """Keep the Repairs flow open so the installer can retry."""
        if self.source != "reauth":
            return self.async_abort(reason=reason)
        if reason == "invalid_auth" and self._gx["security"] == "password":
            return await self.async_step_credentials(error=reason)
        if reason == "pairing_failed":
            return await self.async_step_pairing(error=reason)
        return await self.async_step_reauth_confirm(error=reason)

    async def async_step_connect(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Choose the local MQTT endpoint and security."""
        errors = {}
        if user_input is not None:
            host = user_input["host"].strip()
            if valid_host(host):
                if not self._entry:
                    await self.async_set_unique_id(DOMAIN)
                    self._abort_if_unique_id_configured()
                self._gx = dict(user_input, host=host)
                if user_input["security"] == "reuse":
                    self._gx = {**self._saved, "host": host, "port": user_input.get("port", 8883)}
                    return await self._probe("mqtt")
                self._gx.setdefault("port", 1883 if user_input["security"] == "plaintext" else 8883)
                if expected := self._saved.get("installation_id", self._expected):
                    self._gx["installation_id"] = expected
                if self._gx["security"] == "plaintext":
                    return await self._validate()
                if self._gx["security"] == "pair":
                    return await self.async_step_pairing()
                return await self._probe("mqtt")
            errors["host"] = "invalid_host"

        modes = ["pair", "password"]
        port = vol.UNDEFINED
        if self.source != "reauth":
            modes.append("plaintext")
            port = self._saved.get("port", vol.UNDEFINED)
            if self._saved.get("security") in ("pair", "password"):
                modes.insert(0, "reuse")
        return self.async_show_form(
            step_id="connect",
            data_schema=vol.Schema(
                {
                    vol.Required("host", default=self._saved.get("host", self._host)): str,
                    vol.Optional("port", default=port): cv.port,
                    vol.Required(
                        "security", default=modes[0] if self._entry else self._security
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=modes,
                            translation_key="security",
                        ),
                    ),
                }
            ),
            errors=errors,
        )

    async def async_step_pairing(self, user_input=None, *, error=None) -> ConfigFlowResult:
        """Explain the pairing window before contacting the token endpoint."""
        if user_input is not None:
            self._gx["https_port"] = user_input["https_port"]
            return await self._probe("https")
        return self.async_show_form(
            step_id="pairing",
            errors={"base": error} if error else {},
            description_placeholders={"host": self._gx["host"]},
            data_schema=vol.Schema(
                {
                    vol.Required("https_port", default=self._saved.get("https_port", 443)): cv.port,
                }
            ),
        )

    async def _probe(self, protocol: str) -> ConfigFlowResult:
        """Confirm self-signed or changed certificates before authentication."""
        try:
            port = self._gx["https_port" if protocol == "https" else "port"]
            fingerprint, verified = await probe(self._gx["host"], port)
        except TrustError:
            return await self._connection_error("untrusted")
        except ConnectionError:
            return await self._connection_error("cannot_connect")

        previous = self._saved.get(f"{protocol}_pin")
        self._pending_pin = (protocol, fingerprint)
        if previous == fingerprint or (previous is None and verified):
            return await self.async_step_trust({})
        return await self.async_step_trust()

    async def async_step_trust(self, user_input=None) -> ConfigFlowResult:
        """Use the precise fingerprint displayed to the installer."""
        protocol, fingerprint = self._pending_pin
        previous = self._saved.get(f"{protocol}_pin")
        if user_input is None:
            return self.async_show_form(
                step_id="trust",
                data_schema=vol.Schema({}),
                description_placeholders={
                    "host": self._gx["host"],
                    "protocol": protocol.upper(),
                    "fingerprint": fingerprint,
                    "previous": previous or "—",
                },
            )

        self._gx[f"{protocol}_pin"] = fingerprint
        if protocol == "https":
            self._gx["pairing_id"] = self._saved.get("pairing_id", f"vcc{self.flow_id}")
            try:
                self._gx["username"], self._gx["password"] = await pair(
                    self._gx["host"],
                    self._gx["pairing_id"],
                    fingerprint,
                    port=self._gx["https_port"],
                )
            except AuthenticationError:
                return await self._connection_error("pairing_failed")
            except TrustError:
                return await self._connection_error("untrusted")
            except ConnectionError:
                return await self._connection_error("cannot_connect")
            return await self._probe("mqtt")
        if "password" in self._gx:
            return await self._validate()
        return await self.async_step_credentials()

    async def async_step_credentials(self, user_input=None, *, error=None) -> ConfigFlowResult:
        """Ask for credentials only after MQTT trust is established."""
        if user_input is not None:
            self._gx.update(user_input)
            return await self._validate()
        return self.async_show_form(
            step_id="credentials",
            errors={"base": error} if error else {},
            data_schema=vol.Schema(
                {
                    vol.Required("username"): str,
                    vol.Required("password"): selector.TextSelector(
                        selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                    ),
                }
            ),
        )

    async def _validate(self) -> ConfigFlowResult:
        """Read the identity and release the validation session before review."""
        try:
            identity = await check_identity(self._gx)
        except IdentityError:
            return await self._connection_error("wrong_installation")
        except UnsupportedFirmware:
            return await self._connection_error("unsupported_firmware")
        except TrustError:
            return await self._connection_error("untrusted")
        except AuthenticationError:
            return await self._connection_error("invalid_auth")
        except ConnectionError:
            return await self._connection_error("cannot_connect")

        self._gx["installation_id"] = identity.installation_id
        self._firmware = identity.firmware
        return await self.async_step_review()

    async def async_step_review(self, user_input=None) -> ConfigFlowResult:
        """Bind the reviewed GX without changing the HA controller identity."""
        if user_input is None:
            return self.async_show_form(
                step_id="review",
                data_schema=vol.Schema({}),
                description_placeholders={
                    "installation_id": self._gx["installation_id"],
                    "firmware": self._firmware,
                    "host": self._gx["host"],
                    "port": str(self._gx["port"]),
                },
            )

        if self._entry:
            return self.async_update_reload_and_abort(self._entry, data=self._gx)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title=f"Victron Charge Control ({self._gx['installation_id']})",
            data=self._gx,
        )
