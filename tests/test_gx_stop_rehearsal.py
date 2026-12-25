"""Rehearse the release safety gate against HA and the isolated GX broker."""

import pytest

from custom_components.victron_charge_control.const import DOMAIN
from dev.gx.tests.test_protocol import eventually, traffic

from .test_gx_actions import MODE, OPTIMIZED, status
from .test_gx_flow import controller_instance, gx as gx
from .test_gx_migration import bind, patch_store as patch_store, upgrade
from .test_gx_replay import slot_hour as slot_hour
from .test_gx_telemetry import SENSOR

pytestmark = pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)


async def test_migrated_auto_stop_and_separate_resume(gx, tmp_path, unused_tcp_port, slot_hour):
    await gx.control(phase_loss=True)
    async with controller_instance(tmp_path, unused_tcp_port) as hass:
        entry = await upgrade(hass, gx)
        await hass.services.async_call(DOMAIN, "set_hour_action", {
            "hour": slot_hour, "action": "charge",
        }, blocking=True)
        await bind(hass, gx, entry, choices={"grid_source": "phases", "phase_count": "3"})
        migrated = await status(hass)
        assert not migrated["migration_pending"] and migrated["resume_mode"] == "auto"
        assert migrated["observed"]["permanent"] == 50
        assert hass.states.is_state(MODE, "off")
        assert hass.states.is_state(SENSOR + "grid_power", "unavailable")
        assert not any(path.startswith("W/") for _, path in traffic(gx))
        await gx.control(phase_loss=False)
        await eventually(lambda: hass.states.is_state(SENSOR + "grid_power", "300.0"))
