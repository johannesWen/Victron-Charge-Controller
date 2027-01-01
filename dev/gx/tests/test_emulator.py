"""Public development dashboard checks."""

import aiohttp
import pytest

from dev.gx.lab import simulator


async def test_controls_validate_a_batch_before_applying_it():
    async with simulator() as lab:
        state = await lab.control(soc=0, grid=-300, pv=1000, battery=700, dess=True)
        assert state["soc"] == 0
        # Topology is a protocol fault. The dashboard only accepts its own form fields.
        assert await lab.control(phase_count=1) == state
        for changes in (
            {"soc": 101}, {"grid": True}, {"dess": 1}, {"write_mode": "bad"},
            {"phase_count": True}, {"phase_count": 2},
        ):
            with pytest.raises(aiohttp.ClientResponseError) as error:
                await lab.control(online=False, **changes)
            assert error.value.status == 400
            assert await lab.control() == state


async def test_dashboard_available_without_disclosing_credentials():
    async with simulator() as lab, aiohttp.ClientSession() as session:
        async with session.get(f"https://{lab.host}/", ssl=lab.https_tls) as response:
            assert response.content_type == "text/html"
            dashboard = await response.text()
            assert "GX simulator" in dashboard
            assert lab.password not in dashboard


async def test_bad_json_does_not_change_dashboard_state():
    async with simulator() as lab, aiohttp.ClientSession() as session:
        state = await lab.control()
        async with session.post(
            f"https://{lab.host}/control",
            ssl=lab.https_tls,
            headers={"Content-Type": "application/json"},
            data='{"soc":',
        ) as response:
            assert response.status == 400
        assert await lab.control() == state
