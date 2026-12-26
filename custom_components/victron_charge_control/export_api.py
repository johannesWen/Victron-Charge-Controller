"""Private Home Assistant downloads for completed recordings."""

import asyncio
from datetime import UTC, datetime
import sqlite3
import zlib

from aiohttp import web
import voluptuous as vol

from homeassistant.components.http import HomeAssistantView

from .const import DOMAIN
from .marker_api import admin_recorder
from .recording_export import Archive
from .recording_store import supported, whole_number


def instant(value):
    try:
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo is None:
            raise vol.Invalid("UTC offset required")
        return stamp.astimezone(UTC)
    except (ValueError, OverflowError):
        raise vol.Invalid("Invalid timestamp") from None


_REQUEST = vol.Schema({
    vol.Required("action"): vol.In(["preview", "report", "download", "original"]),
    vol.Optional("start"): vol.All(str, instant),
    vol.Optional("end"): vol.All(str, instant),
    vol.Optional("context_seconds", default=0): vol.All(whole_number, vol.Range(min=0, max=86400)),
    vol.Optional("include_notes", default=False): bool,
    vol.Optional("expected_rows"): vol.All(whole_number, vol.Range(min=0)),
    vol.Required("session_id"): vol.Match(r"^[0-9a-f]{32}$"),
    vol.Optional("variant", default="support"): vol.In(["personal", "support"]),
})
_HEADERS = {"Cache-Control": "no-store"}


class ExportView(HomeAssistantView):
    """Authorize each preview, copy and download separately."""

    url = f"/api/{DOMAIN}/export"
    name = f"api:{DOMAIN}:export"
    max_body_size = 2048

    def __init__(self):
        self.lock = asyncio.Lock()

    async def post(self, request):
        recorder = admin_recorder(request)
        try:
            fields = await request.json()
            options = _REQUEST(fields)
        except (ValueError, OverflowError, vol.Invalid):
            raise web.HTTPBadRequest from None
        session = next((s for s in recorder.recordings if s["session_id"] == options["session_id"]), None)
        if not session:
            raise web.HTTPNotFound
        if options["action"] == "original":
            if supported(session) or set(fields) != {"action", "session_id"}:
                raise web.HTTPBadRequest
            options["variant"] = "personal-original"
        elif not supported(session):
            raise web.HTTPConflict(text="Unsupported recording format. Only the unfiltered Personal original is available.")
        elif "expected_rows" in options and options["expected_rows"] != session["total_rows"]:
            raise web.HTTPPreconditionFailed
        archive = Archive(recorder.store, session, options)
        if archive.start > archive.end or archive.requested_start > archive.end:
            raise web.HTTPBadRequest
        if self.lock.locked():
            raise web.HTTPTooManyRequests
        # Keep export work separate from the recording lock, including on disconnect.
        async with self.lock:
            job = recorder.hass.async_add_executor_job
            try:
                output = await job(archive.build)
            except OverflowError:
                raise web.HTTPInsufficientStorage from None
            except (OSError, sqlite3.Error, zlib.error, KeyError, ValueError, TypeError):
                raise web.HTTPServiceUnavailable from None
            if isinstance(output, dict):
                admin_recorder(request)
                return self.json(output, headers=_HEADERS)
            try:
                admin_recorder(request)
                response = web.StreamResponse(headers={
                    **_HEADERS, "Content-Type": "application/zip",
                    "Content-Disposition": f'attachment; filename="victron-{options["variant"]}.zip"',
                })
                await response.prepare(request)
                while chunk := await job(output.read, 256 * 1024):
                    await response.write(chunk)
                await response.write_eof()
                return response
            finally:
                await job(output.close)
