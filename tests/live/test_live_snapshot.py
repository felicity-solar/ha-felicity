"""Live smoke test against the real Felicity Cloud API.

Run only when credentials are set in .env:

    pytest tests/live/ -v
"""

from __future__ import annotations

import aiohttp
import pytest

from custom_components.felicity_energy.api_cloud import (
    FelicityApiClient,
    FelicityClientConfig,
    FelicitySnapshot,
)
from custom_components.felicity_energy.const import (
    AUTH_MODE_LOGIN,
    GRID_SIGN_POSITIVE_IMPORT,
)


def _make_client(session, token, device_sn, plant_id, base_url) -> FelicityApiClient:
    config = FelicityClientConfig(
        auth_mode=AUTH_MODE_LOGIN,
        api_base_url=base_url,
        open_api_data_base_url=base_url,
        access_token=token,
        device_sn=device_sn,
        plant_id=plant_id,
        grid_power_sign=GRID_SIGN_POSITIVE_IMPORT,
    )
    return FelicityApiClient(session, config)


@pytest.mark.asyncio
async def test_single_installation_snapshot(
    live_single_token,
    live_single_device_sn,
    live_single_plant_id,
    live_api_base_url,
):
    """Fetch one snapshot from the single-inverter test account."""
    async with aiohttp.ClientSession() as session:
        client = _make_client(
            session,
            live_single_token,
            live_single_device_sn,
            live_single_plant_id,
            live_api_base_url,
        )
        snapshot: FelicitySnapshot = await client.async_get_snapshot()

    assert snapshot.has_any_value, "Cloud returned no usable data"
    assert snapshot.solar_power_w is not None or snapshot.battery_soc is not None
    print(
        f"\n[single] solar={snapshot.solar_power_w}W  soc={snapshot.battery_soc}%  "
        f"grid={snapshot.grid_power_w}W  battery={snapshot.battery_power_w}W"
    )
    print(f"         source={snapshot.source}  device_sn={snapshot.device_sn}")
    print(
        f"         work_mode={snapshot.work_mode}"
        f"  last_reported={snapshot.last_reported}"
    )


@pytest.mark.asyncio
async def test_master_slave_installation_snapshot(
    live_master_token,
    live_master_device_sn,
    live_master_plant_id,
    live_api_base_url,
):
    """Fetch one snapshot from the master/slave test account."""
    async with aiohttp.ClientSession() as session:
        client = _make_client(
            session,
            live_master_token,
            live_master_device_sn,
            live_master_plant_id,
            live_api_base_url,
        )
        snapshot: FelicitySnapshot = await client.async_get_snapshot()

    assert snapshot.has_any_value, "Cloud returned no usable data"
    print(
        f"\n[master] solar={snapshot.solar_power_w}W  soc={snapshot.battery_soc}%  "
        f"grid={snapshot.grid_power_w}W  battery={snapshot.battery_power_w}W"
    )
    print(f"         source={snapshot.source}  device_sn={snapshot.device_sn}")
    print(
        f"         work_mode={snapshot.work_mode}"
        f"  last_reported={snapshot.last_reported}"
    )
