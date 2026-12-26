"""HA diagnostics built from a whitelist of non-identifying evidence."""

import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import re

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant

from .victron import AUTH_FAILURE, CONNECTION_FAILURE, IDENTITY_FAILURE
from .victron.runtime import offline_status
from .victron.status import gx_status


# Device-provided names and version suffixes can contain installation details.
_MODELS = {
    "Cerbo GX", "Cerbo GX MK2", "Cerbo-S GX", "Venus GX", "Color Control GX",
    "Ekrano GX", "Octo GX", "MultiPlus-II GX", "EasySolar-II GX", "GX simulator",
}


def _build() -> dict:
    """Identify local installs by content even when RCs share a manifest version."""
    root = Path(__file__).parent
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if path.suffix not in (".py", ".js", ".json") or path.name == "build.json":
            continue
        digest.update(path.relative_to(root).as_posix().encode())
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    manifest = json.loads((root / "manifest.json").read_bytes())
    build = {"version": manifest["version"], "sha256": digest.hexdigest()}
    try:
        metadata = json.loads((root / "build.json").read_bytes())
        tag, commit = metadata["tag"], metadata["commit"]
        if re.fullmatch(r"v?" + re.escape(manifest["version"]) + r"(?:-rc\.\d+)?", tag) and re.fullmatch(
            r"[0-9a-f]{40}", commit,
        ):
            build.update(tag=tag, commit=commit)
    except (OSError, KeyError, TypeError, ValueError):
        pass
    return {
        "build": build,
        "libraries": {name: version(name) for name in ("victron-mqtt", "paho-mqtt")},
    }


def gx_identity(runtime) -> dict:
    """Only share recognized models and the numeric firmware prefix."""
    identity = runtime.identity if runtime else None
    return filtered_identity(identity.model, identity.firmware) if identity else filtered_identity(None, None)


def filtered_identity(model, firmware):
    number = re.match(r"v?\d{1,3}\.\d{2}(?:\.\d{1,3})?(?:~\d{1,3})?", firmware or "")
    return {"model": model if model in _MODELS else "Unknown", "firmware": number[0] if number else None}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: ConfigEntry) -> dict:
    """Return sanitized GX observations without opening a connection or reading HA secrets."""
    report = await hass.async_add_executor_job(_build)
    runtime = entry.runtime_data if entry.state is ConfigEntryState.LOADED else None
    # HA can retain an arbitrary exception string in entry.reason.
    setup_error = {
        AUTH_FAILURE: "authentication_or_trust",
        IDENTITY_FAILURE: "identity_or_firmware",
        CONNECTION_FAILURE: "connection_failed",
    }.get(entry.reason, entry.state.value)
    return {
        **report,
        **gx_identity(runtime),
        "status": gx_status(runtime) if runtime else await offline_status(hass, entry),
        "counters": runtime.counters if runtime else {},
        "last_error": runtime.last_error if runtime else setup_error,
    }
