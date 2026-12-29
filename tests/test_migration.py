"""Config-entry migration and the corrected temperature sensors."""

from __future__ import annotations

import pytest
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.felicity_energy import async_migrate_entry
from custom_components.felicity_energy.const import (
    AUTH_MODE_DEMO,
    CONF_AUTH_MODE,
    CONFIG_FLOW_VERSION,
    DOMAIN,
    LEGACY_TEMPERATURE_SENSORS,
    SENSOR_AMBIENT_TEMP,
    SENSOR_HEAT_SINK_TEMP,
)

SUBENTRY = {
    "subentry_type": "plant",
    "data": {
        "plant_id": "demo",
        "plant_name": "Felicity Demo",
        "device_sn": "DEMO-FELICITY-0001",
    },
    "title": "Felicity Demo",
    "unique_id": "demo",
}


def _entry(version: int) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title="Felicity Test",
        data={CONF_AUTH_MODE: AUTH_MODE_DEMO},
        version=version,
        subentries_data=[SUBENTRY],
    )


@pytest.mark.asyncio
async def test_new_install_exposes_only_the_two_real_temperatures(hass) -> None:
    """Heat sink and ambient exist; the mislabelled 0.13.x entities do not."""
    entry = _entry(CONFIG_FLOW_VERSION)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    registry = er.async_get(hass)
    subentry_id = next(iter(entry.subentries))

    for key in (SENSOR_HEAT_SINK_TEMP, SENSOR_AMBIENT_TEMP):
        entity_id = registry.async_get_entity_id(
            "sensor", DOMAIN, f"{subentry_id}_{key}"
        )
        assert entity_id is not None, key
        assert registry.async_get(entity_id).disabled_by is None, key
        assert hass.states.get(entity_id) is not None, key

    for key in LEGACY_TEMPERATURE_SENSORS:
        assert (
            registry.async_get_entity_id("sensor", DOMAIN, f"{subentry_id}_{key}")
            is None
        ), key


@pytest.mark.asyncio
async def test_migration_removes_the_legacy_temperature_entities(hass) -> None:
    """An entry that already registered them loses the four old entities."""
    entry = _entry(4)
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    subentry_id = next(iter(entry.subentries))

    created: dict[str, str] = {}
    for key in LEGACY_TEMPERATURE_SENSORS:
        entity = registry.async_get_or_create(
            "sensor",
            DOMAIN,
            f"{subentry_id}_{key}",
            config_subentry_id=subentry_id,
            config_entry=entry,
            suggested_object_id=f"felicity_test_{key}",
        )
        created[key] = entity.entity_id

    assert await async_migrate_entry(hass, entry)

    assert entry.version == CONFIG_FLOW_VERSION
    for key, entity_id in created.items():
        assert registry.async_get(entity_id) is None, key
        assert (
            registry.async_get_entity_id("sensor", DOMAIN, f"{subentry_id}_{key}")
            is None
        ), key


@pytest.mark.asyncio
async def test_migration_is_idempotent(hass) -> None:
    """A second run does nothing, because the entry is already at version 5."""
    entry = _entry(4)
    entry.add_to_hass(hass)
    assert await async_migrate_entry(hass, entry)
    assert await async_migrate_entry(hass, entry)
    assert entry.version == CONFIG_FLOW_VERSION


@pytest.mark.asyncio
async def test_reset_clears_the_long_term_statistics(hass) -> None:
    """A discarded counter source also invalidates the old statistics."""
    from custom_components.felicity_energy import _async_clear_statistics_after_reset
    from custom_components.felicity_energy.const import (
        SENSOR_SOLAR_ENERGY,
        SENSOR_SOLAR_MONTH_ENERGY,
    )
    from custom_components.felicity_energy.coordinator import (
        FelicityDataUpdateCoordinator,
    )

    entry = _entry(CONFIG_FLOW_VERSION)
    entry.add_to_hass(hass)
    subentry_id = next(iter(entry.subentries))
    registry = er.async_get(hass)
    entity_id = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{subentry_id}_{SENSOR_SOLAR_ENERGY}",
        config_subentry_id=subentry_id,
        config_entry=entry,
    ).entity_id
    month_entity_id = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{subentry_id}_{SENSOR_SOLAR_MONTH_ENERGY}",
        config_subentry_id=subentry_id,
        config_entry=entry,
    ).entity_id

    from unittest.mock import Mock

    class _Tracker:
        did_reset = True

    # Only device coordinators own an energy tracker; a plant coordinator never
    # reaches the statistics call.
    coordinator = Mock(spec=FelicityDataUpdateCoordinator)
    coordinator.energy_tracker = _Tracker()

    cleared: list = []

    class _Recorder:
        def async_clear_statistics(self, statistic_ids):
            cleared.append(statistic_ids)

    from unittest.mock import patch

    with patch(
        "custom_components.felicity_energy._recorder_instance",
        return_value=_Recorder(),
    ):
        await _async_clear_statistics_after_reset(
            hass, entry, {subentry_id: coordinator}
        )

    assert cleared == [[entity_id, month_entity_id]]


@pytest.mark.asyncio
async def test_no_statistics_call_without_a_reset(hass) -> None:
    from custom_components.felicity_energy import _async_clear_statistics_after_reset

    entry = _entry(CONFIG_FLOW_VERSION)
    entry.add_to_hass(hass)

    class _Tracker:
        did_reset = False

    from unittest.mock import Mock

    from custom_components.felicity_energy.coordinator import (
        FelicityDataUpdateCoordinator,
    )

    coordinator = Mock(spec=FelicityDataUpdateCoordinator)
    coordinator.energy_tracker = _Tracker()

    cleared: list = []

    class _Recorder:
        def async_clear_statistics(self, statistic_ids):
            cleared.append(statistic_ids)

    from unittest.mock import patch

    with patch(
        "custom_components.felicity_energy._recorder_instance",
        return_value=_Recorder(),
    ):
        await _async_clear_statistics_after_reset(hass, entry, {"any": coordinator})

    assert cleared == []
