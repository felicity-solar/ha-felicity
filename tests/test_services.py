"""Tests for the batch write service used by the dashboard Save button."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from homeassistant.exceptions import HomeAssistantError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.felicity_energy.api_cloud import DemoFelicityApiClient
from custom_components.felicity_energy.const import (
    AUTH_MODE_DEMO,
    CONF_AUTH_MODE,
    DOMAIN,
)


async def _setup_entry(hass) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Felicity Test",
        data={CONF_AUTH_MODE: AUTH_MODE_DEMO},
        options={},
        version=5,
        subentries_data=[
            {
                "subentry_type": "plant",
                "data": {
                    "plant_id": "demo",
                    "plant_name": "Felicity Demo",
                    "device_sn": "DEMO-FELICITY-0001",
                },
                "title": "Felicity Demo",
                "unique_id": "demo",
            }
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _data(entry: MockConfigEntry, settings: dict) -> dict:
    return {
        "entry_id": entry.entry_id,
        "plant_id": "demo",
        "settings": settings,
    }


@pytest.mark.asyncio
async def test_service_writes_all_changed_fields_in_one_request(hass) -> None:
    entry = await _setup_entry(hass)
    client = entry.runtime_data.client
    assert isinstance(client, DemoFelicityApiClient)
    client.async_write_device_setting = AsyncMock(
        wraps=client.async_write_device_setting
    )

    result = await hass.services.async_call(
        DOMAIN,
        "set_settings",
        _data(
            entry,
            {
                "grid_auto_start_charge_soc": 30,
                "battery_max_charged_current": 45,
            },
        ),
        blocking=True,
        return_response=True,
    )

    client.async_write_device_setting.assert_awaited_once_with(
        "DEMO-FELICITY-0001",
        {"gridAutoStartChargeSoc": 30, "batteryMaxChargedCurrent": 45},
    )
    assert result["changed"] == [
        "battery_max_charged_current",
        "grid_auto_start_charge_soc",
    ]


@pytest.mark.asyncio
async def test_service_skips_unchanged_values(hass) -> None:
    entry = await _setup_entry(hass)
    client = entry.runtime_data.client
    client.async_write_device_setting = AsyncMock()

    result = await hass.services.async_call(
        DOMAIN,
        "set_settings",
        _data(entry, {"grid_auto_start_charge_soc": 20, "operated_mode": 2}),
        blocking=True,
        return_response=True,
    )

    client.async_write_device_setting.assert_not_awaited()
    assert result == {
        "changed": [],
        "skipped": ["grid_auto_start_charge_soc", "operated_mode"],
    }


@pytest.mark.asyncio
async def test_service_rejects_an_unknown_plant(hass) -> None:
    entry = await _setup_entry(hass)

    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            DOMAIN,
            "set_settings",
            {
                "entry_id": entry.entry_id,
                "plant_id": "nope",
                "settings": {"grid_auto_start_charge_soc": 30},
            },
            blocking=True,
            return_response=True,
        )


@pytest.mark.asyncio
async def test_service_rejects_out_of_range_values(hass) -> None:
    entry = await _setup_entry(hass)
    client = entry.runtime_data.client
    client.async_write_device_setting = AsyncMock()

    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            DOMAIN,
            "set_settings",
            _data(entry, {"battery_max_charged_current": 99}),
            blocking=True,
            return_response=True,
        )

    client.async_write_device_setting.assert_not_awaited()


@pytest.mark.asyncio
async def test_service_rejects_an_inconsistent_soc_pair(hass) -> None:
    entry = await _setup_entry(hass)
    client = entry.runtime_data.client
    client.async_write_device_setting = AsyncMock()

    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            DOMAIN,
            "set_settings",
            _data(
                entry,
                {
                    "gen_auto_start_charge_soc": 95,
                    "gen_auto_exit_charge_soc": 80,
                },
            ),
            blocking=True,
            return_response=True,
        )

    client.async_write_device_setting.assert_not_awaited()
