"""Tests for the problem binary sensor (deviceDataWarn events)."""

from __future__ import annotations

from types import MappingProxyType

import pytest
from homeassistant.config_entries import ConfigSubentry
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.felicity_energy.api_cloud import FelicitySnapshot
from custom_components.felicity_energy.binary_sensor import FelicityProblemSensor
from custom_components.felicity_energy.const import (
    AUTH_MODE_DEMO,
    BINARY_SENSOR_PROBLEM,
    CONF_AUTH_MODE,
    DOMAIN,
)
from custom_components.felicity_energy.open_api import DeviceWarn


class _StubClient:
    resolved_device_sn = "SN1"


class _StubCoordinator:
    """Only what the entity reads: the snapshot and the resolved serial."""

    def __init__(self, data: FelicitySnapshot) -> None:
        self.data = data
        self.client = _StubClient()


def _entry() -> MockConfigEntry:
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


def _subentry() -> ConfigSubentry:
    return ConfigSubentry(
        data=MappingProxyType({"plant_id": "P1", "device_sn": "SN1"}),
        subentry_type="plant",
        title="P1",
        unique_id="P1",
    )


def _entity(data: FelicitySnapshot) -> FelicityProblemSensor:
    return FelicityProblemSensor(_StubCoordinator(data), _entry(), _subentry())


def test_problem_is_unknown_when_the_events_were_not_readable() -> None:
    """An account without Open API access must not look fault-free."""
    assert _entity(FelicitySnapshot()).is_on is None


def test_problem_is_off_without_events() -> None:
    entity = _entity(FelicitySnapshot(warnings=(), warnings_available=True))

    assert entity.is_on is False
    assert entity.extra_state_attributes == {"faults": [], "fault_count": 0}


def test_problem_is_on_for_a_fault() -> None:
    entity = _entity(
        FelicitySnapshot(
            warnings=(
                DeviceWarn(
                    device_sn="SN1",
                    name="Meter comm fail",
                    kind="F",
                    code="42",
                    reported_at=None,
                ),
            ),
            warnings_available=True,
        )
    )

    assert entity.is_on is True
    assert entity.extra_state_attributes["fault_count"] == 1
    assert entity.extra_state_attributes["faults"][0]["code"] == "42"


def test_problem_is_off_for_an_alarm_only() -> None:
    """warringType W is an alarm, not a fault."""
    entity = _entity(
        FelicitySnapshot(
            warnings=(DeviceWarn(name="PV2 Low voltage", kind="W", code="4"),),
            warnings_available=True,
        )
    )

    assert entity.is_on is False
    assert entity.extra_state_attributes["fault_count"] == 0


@pytest.mark.asyncio
async def test_demo_entry_creates_an_off_problem_sensor(hass) -> None:
    entry = _entry()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    registry = er.async_get(hass)
    subentry_id = next(iter(entry.subentries))
    entity_id = registry.async_get_entity_id(
        "binary_sensor", DOMAIN, f"{subentry_id}_{BINARY_SENSOR_PROBLEM}"
    )
    assert entity_id is not None
    state = hass.states.get(entity_id)
    assert state is not None
    assert state.state == "off"
    assert state.attributes["fault_count"] == 0
