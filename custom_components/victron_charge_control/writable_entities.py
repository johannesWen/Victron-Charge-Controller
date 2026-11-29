"""Validate the number entities used to control the ESS."""

from collections.abc import Mapping

from .const import (
    CONF_AC_GRID_SETPOINT_ENTITY,
    CONF_GRID_SETPOINT_ENTITY,
    CONF_MAX_DISCHARGE_POWER_ENTITY,
    CONF_MAX_GRID_FEED_IN_ENTITY,
)


def writable_entity_conflicts(data: Mapping[str, object]) -> dict[str, str]:
    """Report each writable selector that reuses an earlier target."""
    errors = {}
    permanent = data.get(CONF_GRID_SETPOINT_ENTITY)
    seen = {permanent.lower()} if isinstance(permanent, str) else set()
    for key, error in (
        (CONF_AC_GRID_SETPOINT_ENTITY, "distinct_setpoints"),
        (CONF_MAX_GRID_FEED_IN_ENTITY, "distinct_feed_in_limit"),
        (CONF_MAX_DISCHARGE_POWER_ENTITY, "distinct_discharge_limit"),
    ):
        entity_id = data.get(key)
        if not isinstance(entity_id, str) or not entity_id:
            continue
        entity_id = entity_id.lower()
        if entity_id in seen:
            errors[key] = error
        seen.add(entity_id)
    return errors
