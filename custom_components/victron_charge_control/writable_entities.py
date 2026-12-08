"""Validate the number entities used to control the ESS."""

from collections.abc import Mapping

from .const import (
    CONF_AC_GRID_SETPOINT_ENTITY,
    CONF_DC_COUPLED_PV_FEED_IN_ENTITY,
    CONF_GRID_SETPOINT_ENTITY,
    CONF_GX_MINIMUM_SOC_ENTITY,
    CONF_MAX_DISCHARGE_POWER_ENTITY,
    CONF_MAX_GRID_FEED_IN_ENTITY,
)


def writable_entity_conflicts(data: Mapping[str, object]) -> dict[str, str]:
    """Keep control outputs distinct and the GX minimum SOC reference read-only."""
    errors = {}
    seen = {
        entity.lower() for entity in (
            data.get(CONF_GRID_SETPOINT_ENTITY), data.get(CONF_DC_COUPLED_PV_FEED_IN_ENTITY),
        ) if isinstance(entity, str) and entity
    }
    for key, error in (
        (CONF_AC_GRID_SETPOINT_ENTITY, "distinct_setpoints"),
        (CONF_MAX_GRID_FEED_IN_ENTITY, "distinct_feed_in_limit"),
        (CONF_MAX_DISCHARGE_POWER_ENTITY, "distinct_discharge_limit"),
        (CONF_GX_MINIMUM_SOC_ENTITY, "distinct_soc_reference"),
    ):
        entity_id = data.get(key)
        if not isinstance(entity_id, str) or not entity_id:
            continue
        entity_id = entity_id.lower()
        if entity_id in seen:
            errors[key] = error
        seen.add(entity_id)
    return errors
