"""Private marker text travels in HTTP bodies, outside HA's WebSocket frame logs."""

from aiohttp import web
import voluptuous as vol

from homeassistant.components.http import KEY_HASS, KEY_HASS_USER, HomeAssistantView

from .const import DOMAIN
from .recording import COMMENT, RecordingError
from .services import _get_coordinator

_NOTE = vol.Schema({vol.Required("comment"): COMMENT})
_PAGE = vol.Schema({
    vol.Required("session_id"): vol.Match(r"^[0-9a-f]{32}$"),
    vol.Required("offset"): vol.All(vol.Coerce(int), vol.Range(min=0, max=2**31 - 1)),
    vol.Required("limit"): vol.All(vol.Coerce(int), vol.Range(min=1, max=100)),
})


class MarkerView(HomeAssistantView):
    """Check active administrator access on every read and write."""

    url = f"/api/{DOMAIN}/markers"
    name = f"api:{DOMAIN}:markers"
    max_body_size = 8192

    def _recorder(self, request):
        user = request[KEY_HASS_USER]
        if not user.is_active or not user.is_admin:
            raise web.HTTPForbidden
        coordinator = _get_coordinator(request.app[KEY_HASS])
        if not (recorder := getattr(coordinator, "recorder", None)):
            raise web.HTTPNotFound
        return recorder

    async def post(self, request):
        recorder = self._recorder(request)
        try:
            fields = _NOTE(await request.json())
        except (ValueError, vol.Invalid):
            raise web.HTTPBadRequest from None
        try:
            return self.json(await recorder.execute("mark", fields, card=True))
        except RecordingError as err:
            return self.json({"code": err.code}, status_code=400)

    async def get(self, request):
        recorder = self._recorder(request)
        try:
            page = await recorder.execute("details", _PAGE(dict(request.query)), card=True)
        except vol.Invalid:
            raise web.HTTPBadRequest from None
        except RecordingError as err:
            return self.json({"code": err.code}, status_code=404)
        return self.json({
            str(row["sequence"]): row["private_note"] for row in page["rows"] if "private_note" in row
        }, headers={"Cache-Control": "no-store"})
