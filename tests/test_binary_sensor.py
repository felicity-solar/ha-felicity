"""Tests for the separate fault and alarm text sensors."""

from __future__ import annotations

import pytest
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.felicity_energy.api_cloud import FelicitySnapshot
from custom_components.felicity_energy.const import (
    AUTH_MODE_DEMO,
    CONF_AUTH_MODE,
    DOMAIN,
    SENSOR_ALARM,
    SENSOR_PROBLEM,
)
from custom_components.felicity_energy.open_api import DeviceWarn
from custom_components.felicity_energy.sensor import _alarm_code, _problem_code


def _config_entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title="Felicity Test",
        data={CONF_AUTH_MODE: AUTH_MODE_DEMO},
        version=5,
        subentries_data=[
            {
                "subentry_type": "plant",
                "data": {"plant_id": "demo", "device_sn": "DEMO-FELICITY-0001"},
                "title": "Felicity Demo",
                "unique_id": "demo",
            }
        ],
    )


def test_problem_code_is_unknown_when_events_were_not_readable() -> None:
    """An account without Open API access must not look fault-free."""
    assert _problem_code(FelicitySnapshot()) is None
    assert _alarm_code(FelicitySnapshot()) is None


def test_problem_code_is_dash_without_events() -> None:
    data = FelicitySnapshot(warnings=(), warnings_available=True)
    assert _problem_code(data) == "-"
    assert _alarm_code(data) == "-"


def test_fault_and_alarm_are_reported_separately() -> None:
    data = FelicitySnapshot(
        warnings=(
            DeviceWarn(name="PV2 Low voltage", kind="W", code="4"),
            DeviceWarn(name="Meter comm fail", kind="F", code="42"),
        ),
        warnings_available=True,
    )

    assert _problem_code(data) == "42"
    assert _alarm_code(data) == "4"


def test_alarm_code_is_shown_without_a_fault() -> None:
    data = FelicitySnapshot(
        warnings=(DeviceWarn(name="PV2 Low voltage", kind="W", code="4"),),
        warnings_available=True,
    )

    assert _problem_code(data) == "-"
    assert _alarm_code(data) == "4"


@pytest.mark.asyncio
async def test_problem_sensor_replaces_the_old_binary_sensor(hass) -> None:
    entry = _config_entry()
    entry.add_to_hass(hass)
    subentry_id = next(iter(entry.subentries))
    unique_id = f"{subentry_id}_{SENSOR_PROBLEM}"
    registry = er.async_get(hass)
    assert registry.async_get_or_create(
        "binary_sensor", DOMAIN, unique_id, config_entry=entry
    ).entity_id

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert registry.async_get_entity_id("binary_sensor", DOMAIN, unique_id) is None
    entity_id = registry.async_get_entity_id("sensor", DOMAIN, unique_id)
    assert entity_id is not None
    assert hass.states.get(entity_id).state == "-"

    alarm_id = registry.async_get_entity_id(
        "sensor", DOMAIN, f"{subentry_id}_{SENSOR_ALARM}"
    )
    assert alarm_id is not None
    assert hass.states.get(alarm_id).state == "-"
