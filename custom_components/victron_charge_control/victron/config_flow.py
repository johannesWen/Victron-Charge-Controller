"""GX connection, pairing and read-only capability checks.

Adapted from tomer-w/ha-victron-mqtt, custom_components/victron_mqtt/config_flow.py
at 763a71b3e6260b3c0da63de2c004ea3f50402271. Copyright Tomer (tomer-w) and contributors,
Apache License 2.0. Changed SSDP, default ports, validation, pairing and reauth
to bind one installation, verify separate TLS pins and never downgrade.
"""

from __future__ import annotations

from typing import Any, Literal

import voluptuous as vol
from homeassistant import data_entry_flow
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import selector
from homeassistant.helpers.service_info.ssdp import SsdpServiceInfo

from ..const import CONF_GRID_POWER_ENTITY, CONF_GX_MINIMUM_SOC_ENTITY, DOMAIN
from .client import IdentityError, UnsupportedFirmware, inspect_gx
from .discovery import discovered_host, valid_host
from .metrics import ROLES, SERVICES, Reading, Reports
from .trust import AuthenticationError, TrustError, pair, probe


type ReviewStep = Literal["prices", "confirm", "save"]

CONNECTION_FIELDS = {
    "host", "port", "security", "username", "password", "mqtt_pin", "https_pin",
    "https_port", "pairing_id", "installation_id",
}

# Keep the markup out of translation strings so ICU only processes the text.
DETAILS_PLACEHOLDERS = {
    "details_start": "<details><summary>",
    "details_body": "</summary>",
    "details_end": "</details>",
}


class GXConfigFlow(ConfigFlow):
    """Offer the same GX connection choices after discovery or manual setup."""

    _gx: dict[str, Any]
    _entry: ConfigEntry | None = None
    _pending_pin: tuple[str, str]

    _host: str = ""
    _security: str = "pair"
    _expected: str | None = None
    _replace = False
    _firmware: str
    _reports: Reports
    _service_choices: dict[str, str]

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

    @property
    def _transport(self):
        """A new GX must establish its own pins, credentials and installation ID."""
        return {} if self._replace else self._saved

    async def async_step_reauth(self, entry_data) -> ConfigFlowResult:
        """Only reauthenticate the affected GX entry, with its current transport."""
        self._entry = self._get_reauth_entry()
        self._original = self._entry.data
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
            self._replace = user_input.pop("replace_gx", False)
            if self._replace and user_input["security"] == "reuse":
                errors["security"] = "new_credentials"
            elif valid_host(host):
                if not self._entry:
                    await self.async_set_unique_id(DOMAIN)
                    self._abort_if_unique_id_configured()
                self._gx = dict(user_input, host=host)
                if user_input["security"] == "reuse":
                    self._gx = {k: v for k, v in self._saved.items() if k in CONNECTION_FIELDS}
                    self._gx.update(host=host, port=user_input.get("port", 8883))
                    return await self._probe("mqtt")
                self._gx.setdefault("port", 1883 if user_input["security"] == "plaintext" else 8883)
                if expected := self._transport.get("installation_id", self._expected):
                    self._gx["installation_id"] = expected
                if self._gx["security"] == "plaintext":
                    return await self._validate()
                if self._gx["security"] == "pair":
                    return await self.async_step_pairing()
                return await self._probe("mqtt")
            else:
                errors["host"] = "invalid_host"

        extra = {}
        if self.source == "reconfigure" and "installation_id" in self._saved:
            extra[vol.Optional("replace_gx", default=self._replace)] = bool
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
                    **extra,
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
                    vol.Required("https_port", default=self._transport.get("https_port", 443)): cv.port,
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

        previous = self._transport.get(f"{protocol}_pin")
        self._pending_pin = (protocol, fingerprint)
        if previous == fingerprint or (previous is None and verified):
            return await self.async_step_trust({})
        return await self.async_step_trust()

    async def async_step_trust(self, user_input=None) -> ConfigFlowResult:
        """Use the precise fingerprint displayed to the installer."""
        protocol, fingerprint = self._pending_pin
        previous = self._transport.get(f"{protocol}_pin")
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
            self._gx["pairing_id"] = self._transport.get("pairing_id", f"vcc{self.flow_id}")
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

    async def _validate(self, binding=None, *, next_step: ReviewStep = "prices") -> ConfigFlowResult:
        """Read the identity and release the validation session before review."""
        try:
            identity, reports = await inspect_gx(self._gx)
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

        if self._entry and any(
            self._original.get(key) != self._saved.get(key) for key in CONNECTION_FIELDS | {"binding"}
        ):
            return self.async_abort(reason="entry_changed")
        if self._replace and self._saved["installation_id"] == identity.installation_id:
            return self.async_abort(reason="same_installation")
        self._gx["installation_id"] = identity.installation_id
        self._firmware = identity.firmware
        self._model = identity.model
        changed = False
        if binding is None:
            self._service_choices = {}
        elif self.source != "reauth":
            binding = dict(binding)
            saved = self._transport.get("binding", {})
            for service, key in SERVICES.items():
                previous = self._reports.instances(service)
                current = reports.instances(service)
                # A saved default or earlier explicit choice can differ from
                # the sole detected instance. Remember it over repeated reviews.
                if key in binding and (key in saved or key in self._service_choices or previous != [binding[key]]):
                    self._service_choices[key] = binding[key]
                if previous == current:
                    continue
                changed = True
                choice = self._service_choices.get(key)
                if choice == "none" or choice in current:
                    binding[key] = choice
                else:
                    binding.pop(key, None)
                    self._service_choices.pop(key, None)
        reports.known_guards.update(self._transport.get("runtime_guards", ()))
        if binding is not None:
            reports.known_guards.update(self._reports.known_guards)
        self._reports = reports
        return await self._review(binding, changed=changed, next_step=next_step)

    def _review_fields(self, binding) -> tuple[vol.Schema, dict]:
        """Return the editable choices and the complete selection for this snapshot."""
        saved = self._transport.get("binding", {})
        if self.source == "reauth":
            return vol.Schema({}), saved
        fields = {}
        defaults = {}
        attempted = binding or {}

        def add(key, options, default, *, visible=None):
            if key in saved and saved[key] not in options:
                options.append(saved[key])
            default = saved.get(key, default)
            if attempted.get(key) in options:
                default = attempted[key]
            if default is not vol.UNDEFINED:
                defaults[key] = default
            if len(options) < 2:
                return
            config = selector.SelectSelectorConfig(
                options=options, mode=selector.SelectSelectorMode.DROPDOWN,
            )
            if key in ("grid_source", "phase_count"):
                config["translation_key"] = key
            elif key == "meter":
                config["options"] = [
                    {"value": value, "label": "No GX meter" if value == "none" else f"Grid meter {value}"}
                    for value in options
                ]
            # HA otherwise fills a required select with its first option, even
            # when the schema deliberately has no default for an ambiguous GX.
            marker = data_entry_flow.Required(
                key, default=default, visible=visible,
                description={"suggested_value": ""} if default is vol.UNDEFINED else None,
            )
            fields[marker] = selector.SelectSelector(config)

        for service, key in SERVICES.items():
            instances = self._reports.instances(service)
            default = instances[0] if len(instances) == 1 else vol.UNDEFINED
            choices = instances + ["none"] if key == "meter" else instances
            add(key, choices, default if instances else "none")
        phases = self._reports.read("phases").value
        default_source = "phases" if phases in (1, 3) else "none"
        if self._saved.get(CONF_GRID_POWER_ENTITY):
            default_source = vol.UNDEFINED
        sources = ["phases", "meter", "external", "none"]
        if "meter" not in fields:
            sources.remove("meter")
        add("grid_source", sources, default_source)
        add(
            "phase_count", ["1", "3", "none"], str(int(phases)) if phases in (1, 3) else "none",
            visible={"field": "grid_source", "value": "phases"},
        )
        opted_in = bool(
            self._saved.get("binding", {}).get("recovery") or self._saved.get(CONF_GX_MINIMUM_SOC_ENTITY)
        )
        recovery = attempted.get("recovery", saved.get("recovery", opted_in))
        defaults["recovery"] = recovery
        if opted_in or recovery or any(
            self._reports.read("minimum_soc", instance).value is not None
            for instance in self._reports.instances("settings")
        ):
            fields[vol.Required("recovery", default=recovery)] = bool
        return vol.Schema(fields), defaults

    def _review_instances(self, service: str, selected: dict):
        """Show the selected instance first, including during an outage."""
        instances = self._reports.instances(service)
        pinned = selected.get(SERVICES.get(service))
        if pinned and pinned != "none":
            yield pinned, f"{pinned} (selected)"
        elif not instances:
            yield "—", "—"
        for instance in instances:
            if instance != pinned:
                yield instance, instance

    @staticmethod
    def _grid_summary(selected: dict, power: Reading) -> str:
        source = selected.get("grid_source")
        if source == "meter":
            label = f"meter {selected.get('meter', 'unselected')}"
        elif source == "phases":
            label = {"1": "1 phase", "3": "3 phases"}.get(selected.get("phase_count"), "unconfirmed phases")
        elif source == "external":
            return "Selected grid power · external HA sensor"
        else:
            return "No grid power selected"
        display = f"{power.value:g} W" if power.value is not None else power.state
        return f"Selected grid power · {label} · {display}"

    @staticmethod
    def _service_summary(selected: dict) -> str:
        return " · ".join(
            f"{label} {selected[key]}" for key, label in (
                ("settings", "Settings"), ("hub4", "RAM override"), ("meter", "Grid meter"),
            ) if key in selected
        )

    def _summary(self, selected: dict, power: Reading) -> str:
        lines = [self._grid_summary(selected, power)]
        for service in ("system", *SERVICES):
            for instance, title in self._review_instances(service, selected):
                values = []
                for key, role in ROLES.items():
                    if role.service == service:
                        reading = self._reports.read(key, instance)
                        display = (f"{reading.value} {role.unit}".strip()
                                   if reading.state == "valid" else reading.state)
                        values.append(f"{role.label} {display}")
                lines.append(f"**{service} {title}** · " + ", ".join(values))
        total = self._reports.status({**selected, "grid_source": "phases"}).grid_power.value
        lines.append("Phase total unavailable" if total is None else f"Phase total {total:g} W")
        return "\n\n".join(lines)

    async def _review(self, binding=None, *, changed=False, next_step: ReviewStep = "prices") -> ConfigFlowResult:
        schema, selected = self._review_fields(binding)
        status = self._reports.status(selected)
        errors = {"base": "gx_changed"} if changed else {}
        if binding is not None and not changed:
            if self.source == "reauth":
                return self.async_update_reload_and_abort(self._entry, data=self._connection_data(selected))
            # _validate has checked that the candidates still match the reviewed GX.
            # Include the single-instance services that had no editable form field.
            errors.update(status.binding_errors(selected))
            if not errors:
                return await self._reviewed(selected, next_step=next_step)

        blockers = [
            f"Choose a {'RAM override' if key == 'hub4' else key} instance"
            for key in SERVICES.values() if key not in selected
        ]
        for key in status.blockers:
            service = ROLES[key].service
            if service == "system" or SERVICES[service] in selected:
                blockers.append(f"{ROLES[key].label} {status.readings[key].state}")
        guards = []
        for instance, title in self._review_instances("settings", selected):
            evidence = self._reports.status({"settings": instance}).guards
            result = "No conflicts detected"
            if not evidence.clear:
                result = "Monitoring only · " + ", ".join(evidence.conflicts)
            prefix = f"Settings {title} · " if "settings" in schema.schema or self.source == "reauth" else ""
            guards.append(f"{prefix}{evidence.mode} · {result}")
        fixed = {
            key: value for key, value in selected.items()
            if key not in schema.schema and value != "none"
        }
        return self.async_show_form(
            step_id="review",
            data_schema=schema,
            errors=errors,
            description_placeholders={
                **DETAILS_PLACEHOLDERS,
                "services": self._service_summary(fixed) or "See technical details",
                "capabilities": self._summary(selected, status.grid_power),
                "blockers": ", ".join(blockers) or "None",
                "guards": "\n\n".join(guards),
                "installation_id": self._gx["installation_id"],
                "firmware": self._firmware,
                "model": self._model,
                "host": self._gx["host"],
                "port": str(self._gx["port"]),
            },
        )

    async def async_step_review(self, user_input=None) -> ConfigFlowResult:
        """Recheck the bound installation before committing a preview."""
        if user_input is None:
            return await self._review()
        return await self._validate(user_input)

    def _connection_data(self, binding: dict) -> dict:
        """Preserve controller settings and remove credentials of the old transport."""
        return {
            **{k: v for k, v in self._saved.items() if k not in CONNECTION_FIELDS},
            **self._gx,
            "binding": binding,
            "runtime_guards": sorted(self._reports.known_guards),
        }
