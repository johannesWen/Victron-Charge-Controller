#!/usr/bin/env python3
"""Initialize the local dev Home Assistant through its onboarding/config APIs."""

from __future__ import annotations

import json
import os
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

DOMAIN = "victron_charge_control"
ENTRY_PATH = f"/api/config/config_entries/entry?domain={DOMAIN}"
DEV_URL = "http://homeassistant:8123"
CLIENT_ID = "http://localhost:8123/"
ENTITIES = {
    "battery_soc_entity": "sensor.battery_soc",
    "grid_setpoint_entity": "number.grid_setpoint",
    "ac_grid_setpoint_entity": "number.ac_grid_setpoint",
    "epex_spot_entity": "sensor.epex_spot_price",
    "max_grid_feed_in_entity": "number.max_grid_feed_in",
    "max_discharge_power_entity": "number.max_discharge_power",
    "grid_consumer_entity": "sensor.grid_consumer_power",
    "grid_consumption_entity": "sensor.grid_consumption_energy",
    "grid_feed_in_energy_entity": "sensor.grid_feed_in_energy",
    "solar_surplus_entity": "sensor.solar_surplus",
}


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Client:
    def __init__(self, url: str) -> None:
        if url.rstrip("/") != DEV_URL:
            raise RuntimeError(f"Bootstrap requires the devcontainer simulator at {DEV_URL}")
        self.opener = build_opener(ProxyHandler({}), NoRedirects())
        self.token = None

    def request(self, path: str, data=None, *, form=False):
        headers = {}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        body = None
        if data is not None:
            headers["Content-Type"] = (
                "application/x-www-form-urlencoded" if form else "application/json"
            )
            body = (urlencode(data) if form else json.dumps(data)).encode()
        with self.opener.open(Request(DEV_URL + path, body, headers), timeout=30) as response:
            content = response.read()
            return json.loads(content) if content else None


def wait_for(check, description: str):
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        try:
            if result := check():
                return result
        except HTTPError as error:
            if error.code not in (404, 502, 503):
                raise
        except (URLError, TimeoutError):
            pass
        time.sleep(2)
    raise RuntimeError(f"Timed out waiting for {description}")


def authenticate(client: Client, steps: list, username: str, password: str):
    if any(step["step"] == "user" and not step["done"] for step in steps):
        result = client.request("/api/onboarding/users", {
            "name": "Victron Developer", "username": username,
            "password": password, "client_id": CLIENT_ID, "language": "en",
        })
        code = result["auth_code"]
    else:
        flow = client.request("/auth/login_flow", {
            "client_id": CLIENT_ID, "handler": ["homeassistant", None],
            "redirect_uri": CLIENT_ID,
        })
        result = client.request(f"/auth/login_flow/{flow['flow_id']}", {
            "client_id": CLIENT_ID, "username": username, "password": password,
        })
        if result.get("type") != "create_entry":
            raise RuntimeError(
                "Login failed. Set HA_DEV_USERNAME and HA_DEV_PASSWORD to an existing "
                "administrator account; the bootstrap does not reset accounts."
            )
        code = result["result"]
    tokens = client.request("/auth/token", {
        "grant_type": "authorization_code", "code": code, "client_id": CLIENT_ID,
    }, form=True)
    client.token = tokens["access_token"]
    return tokens["refresh_token"]


def configure_integration(client: Client) -> bool:
    """Create the mock integration if needed and report whether it was created."""
    if client.request(ENTRY_PATH):
        print("Charge Control is already configured; preserving its settings.", flush=True)
        return False
    wait_for(
        lambda: set(ENTITIES.values()) <= {
            state["entity_id"] for state in client.request("/api/states")
            if state["state"] not in ("unknown", "unavailable")
        },
        "dummy entities",
    )
    flow = client.request("/api/config/config_entries/flow", {
        "handler": DOMAIN, "show_advanced_options": False,
    })
    if flow.get("type") == "menu":
        flow = client.request(f"/api/config/config_entries/flow/{flow['flow_id']}", {
            "next_step_id": "entities",
        })
    if flow.get("type") != "form" or flow.get("step_id") not in ("entities", "user"):
        raise RuntimeError(f"Unexpected integration setup response: {flow.get('type')}")
    result = client.request(f"/api/config/config_entries/flow/{flow['flow_id']}", ENTITIES)
    if result.get("type") != "create_entry":
        raise RuntimeError(f"Integration setup failed: {result.get('errors', result.get('reason'))}")
    return True


def wait_for_integration(client: Client) -> None:
    print("Waiting for Charge Control to load.", flush=True)
    last_status = None

    def check():
        nonlocal last_status
        entries = client.request(ENTRY_PATH)
        enabled = [entry for entry in entries if entry.get("disabled_by") is None]
        if entries and not enabled:
            raise RuntimeError(
                "Charge Control is disabled. Enable it in Settings → Devices & services "
                "and rerun the bootstrap."
            )
        states = {entry["state"] for entry in enabled}
        if "loaded" in states:
            return True
        if states and states <= {"setup_error", "migration_error", "failed_unload"}:
            entry = enabled[0]
            reason = entry.get("reason") or (
                "Check the Charge Control integration and logs in Home Assistant, "
                "resolve the setup issue, and rerun the bootstrap."
            )
            raise RuntimeError(f"Charge Control failed to load ({entry['state']}). {reason}")
        status = ", ".join(sorted(states)) or "entry pending"
        if status != last_status:
            print(f"Charge Control status: {status}", flush=True)
            last_status = status
        return False

    wait_for(check, "Charge Control to load")


def enable_auto_mode(client: Client) -> None:
    mode = f"select.{DOMAIN}_control_mode"
    wait_for(
        lambda: client.request(f"/api/states/{mode}").get("state")
        not in (None, "unknown", "unavailable"),
        "Charge Control entities",
    )
    client.request("/api/services/select/select_option", {"entity_id": mode, "option": "auto"})
    print("Charge Control configured with dummy entities in Auto mode.")


def configure_solcast(client: Client) -> None:
    """Optionally create Solcast through its user flow without exposing responses."""
    api_key = os.environ.get("SOLCAST_API_KEY", "").strip()
    if not api_key:
        print(
            "SOLCAST_API_KEY is blank; skipping optional Solcast configuration. "
            "The devcontainer uses synthetic PV test data when no Solcast entry exists."
        )
        return
    try:
        if client.request("/api/config/config_entries/entry?domain=solcast_solar"):
            print("Solcast is already configured; preserving its settings and API key.")
            return
        flow = client.request("/api/config/config_entries/flow", {
            "handler": "solcast_solar", "show_advanced_options": False,
        })
        if flow.get("type") != "form" or flow.get("step_id") != "user":
            raise RuntimeError("Unexpected Solcast setup step")
        result = client.request(f"/api/config/config_entries/flow/{flow['flow_id']}", {
            "api_key": api_key, "api_limit": "10", "auto_update": "1",
        })
        if result.get("type") != "create_entry":
            raise RuntimeError("Solcast setup did not create an entry")
        print("Solcast configured with 10 API calls/day and daylight forecast updates.")
    except Exception:
        # Optional setup must not block Victron or echo upstream errors containing credentials.
        print("Optional Solcast setup failed; check its configuration in Home Assistant.", file=sys.stderr)


def bootstrap(client: Client, username: str, password: str) -> None:
    wait_for(lambda: client.request("/manifest.json"), "Home Assistant")
    try:
        marker = client.request("/local/victron-simulator.json")
    except (HTTPError, ValueError) as error:
        raise RuntimeError("Cannot verify the devcontainer simulator marker") from error
    if marker != {"simulator": "victron-v2"}:
        raise RuntimeError("Unexpected devcontainer simulator marker")

    try:
        steps = client.request("/api/onboarding")
    except HTTPError as error:
        if error.code != 404:
            raise
        steps = []  # Home Assistant removes onboarding routes after a restart.
    refresh_token = authenticate(client, steps, username, password)
    completed = False
    try:
        for step in steps:
            if step["done"] or step["step"] == "user":
                continue
            data = {"client_id": CLIENT_ID, "redirect_uri": CLIENT_ID} if step["step"] == "integration" else {}
            client.request(f"/api/onboarding/{step['step']}", data)
        created = configure_integration(client)
        wait_for_integration(client)
        if created:
            enable_auto_mode(client)
        configure_solcast(client)
        print("Development dashboard ready: http://localhost:8123/victron-dev/settings")
        completed = True
    finally:
        try:
            client.request("/auth/token", {"action": "revoke", "token": refresh_token}, form=True)
        except BaseException:
            if completed:
                raise
            print("Warning: Could not revoke the temporary Home Assistant token.", file=sys.stderr)


if __name__ == "__main__":
    try:
        bootstrap(
            Client(os.environ.get("HA_DEV_URL", DEV_URL)),
            os.environ.get("HA_DEV_USERNAME", "dev"),
            os.environ.get("HA_DEV_PASSWORD", "victron-dev"),
        )
    except HTTPError as error:
        print(f"Home Assistant bootstrap failed: {error.url}: HTTP {error.code}", file=sys.stderr)
        sys.exit(1)
    except (RuntimeError, URLError, TimeoutError) as error:
        print(f"Home Assistant bootstrap failed: {error}", file=sys.stderr)
        sys.exit(1)
