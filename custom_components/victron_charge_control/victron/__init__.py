"""Local GX transport and control."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import Context, HomeAssistant


AUTH_FAILURE = "Check GX credentials and TLS trust"
IDENTITY_FAILURE = "Check the bound GX installation and Venus OS version"
CONNECTION_FAILURE = "Cannot connect to GX"


def is_gx_entry(entry: ConfigEntry) -> bool:
    """Identify a direct GX connection by its bound installation."""
    return "installation_id" in entry.data


async def is_direct_operator(hass: HomeAssistant, context: Context | None) -> bool:
    """Require a direct, active user instead of a script, automation or system context."""
    from homeassistant.helpers.script import script_stack_cv

    # User-started HA scripts inherit the caller's user ID and parent ID.
    if script_stack_cv.get() or not context or not context.user_id or context.parent_id:
        return False
    user = await hass.auth.async_get_user(context.user_id)
    return bool(user and user.is_active and not user.system_generated)
