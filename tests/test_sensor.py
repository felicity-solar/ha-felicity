"""End-to-end sensor tests with demo data and failure injection."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.const import (
    PERCENTAGE,
    UnitOfElectricCurrent,
    UnitOfEnergy,
    UnitOfPower,
)
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.felicity_energy.api_cloud import (
    DemoFelicityApiClient,
    FelicityConnectionError,
    FelicitySnapshot,
)
from custom_components.felicity_energy.const import (
    AUTH_MODE_DEMO,
    CONF_AUTH_MODE,
    DOMAIN,
    SENSOR_BATTERY_CHARGE_ENERGY,
    SENSOR_BATTERY_DISCHARGE_ENERGY,
    SENSOR_BATTERY_MAX_CHARGED_CURRENT,
    SENSOR_BATTERY_MAX_DISCHARGE_CURRENT,
    SENSOR_BATTERY_POWER,
    SENSOR_BATTERY_SOC,
    SENSOR_COLLECTOR_SN,
    SENSOR_DEVICE_MODEL,
    SENSOR_DEVICE_STATUS,
    SENSOR_GEN_AUTO_EXIT_CHARGE_SOC,
    SENSOR_GEN_AUTO_START_CHARGE_SOC,
    SENSOR_GRID_AUTO_EXIT_CHARGE_SOC,
    SENSOR_GRID_AUTO_START_CHARGE_SOC,
    SENSOR_GRID_EXPORT_ENERGY,
    SENSOR_GRID_IMPORT_ENERGY,
    SENSOR_GRID_POWER,
    SENSOR_HOME_ENERGY,
    SENSOR_LAST_FAULT,
    SENSOR_OPERATED_MODE,
    SENSOR_SOLAR_ENERGY,
    SENSOR_SOLAR_GENERATION_POWER,
)
from custom_components.felicity_energy.open_api import (
    OPERATED_MODE_LABELS,
    DeviceWarn,
)

POWER_KEYS = (
    SENSOR_SOLAR_GENERATION_POWER,
    SENSOR_BATTERY_SOC,
    SENSOR_BATTERY_POWER,
    SENSOR_GRID_POWER,
)

ENERGY_KEYS = (
    SENSOR_SOLAR_ENERGY,
    SENSOR_GRID_IMPORT_ENERGY,
    SENSOR_GRID_EXPORT_ENERGY,
    SENSOR_BATTERY_CHARGE_ENERGY,
    SENSOR_BATTERY_DISCHARGE_ENERGY,
    SENSOR_HOME_ENERGY,
)

# Diagnostic sensors fed by deviceDataBasic / deviceSetting.
DIAGNOSTIC_KEYS = (
    SENSOR_COLLECTOR_SN,
    SENSOR_DEVICE_STATUS,
    SENSOR_DEVICE_MODEL,
    SENSOR_OPERATED_MODE,
    SENSOR_GRID_AUTO_START_CHARGE_SOC,
    SENSOR_GRID_AUTO_EXIT_CHARGE_SOC,
    SENSOR_GEN_AUTO_START_CHARGE_SOC,
    SENSOR_GEN_AUTO_EXIT_CHARGE_SOC,
    SENSOR_BATTERY_MAX_CHARGED_CURRENT,
    SENSOR_BATTERY_MAX_DISCHARGE_CURRENT,
)

ENTITY_KEYS = POWER_KEYS + ENERGY_KEYS + DIAGNOSTIC_KEYS


async def _setup_demo_entry(hass) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Felicity Test",
        data={CONF_AUTH_MODE: AUTH_MODE_DEMO},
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


def _subentry_id(entry: MockConfigEntry) -> str:
    return next(iter(entry.subentries))


def _entity_id(hass, entry: MockConfigEntry, key: str) -> str:
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id(
        "sensor", DOMAIN, f"{_subentry_id(entry)}_{key}"
    )
    assert entity_id is not None
    return entity_id


@pytest.mark.asyncio
async def test_all_sensors_are_created_with_units(hass) -> None:
    entry = await _setup_demo_entry(hass)

    states = {key: hass.states.get(_entity_id(hass, entry, key)) for key in ENTITY_KEYS}
    assert all(state is not None for state in states.values())
    assert all(
        state.state not in ("unavailable", "unknown") for state in states.values()
    )

    solar = states[SENSOR_SOLAR_GENERATION_POWER]
    assert solar.attributes["unit_of_measurement"] == UnitOfPower.WATT
    assert solar.attributes["device_class"] == "power"
    assert solar.attributes["state_class"] == "measurement"
    assert solar.attributes["source"] == "demo"

    soc = states[SENSOR_BATTERY_SOC]
    assert soc.attributes["unit_of_measurement"] == PERCENTAGE
    assert soc.attributes["device_class"] == "battery"
    assert 20 <= float(soc.state) <= 100

    for key in ENERGY_KEYS:
        energy = states[key]
        assert energy.attributes["unit_of_measurement"] == UnitOfEnergy.KILO_WATT_HOUR
        assert energy.attributes["device_class"] == "energy"
        assert energy.attributes["state_class"] == "total_increasing"
        assert float(energy.state) >= 0.0

    device = dr.async_get(hass).async_get_device(
        identifiers={(DOMAIN, f"{entry.entry_id}:demo")}
    )
    assert device is not None
    assert device.manufacturer == "Felicity Solar"
    assert device.serial_number == "DEMO-FELICITY-0001"


@pytest.mark.asyncio
async def test_energy_sensors_accumulate(hass) -> None:
    with patch(
        "custom_components.felicity_energy.energy.time",
        side_effect=[1000.0, 1060.0],
    ):
        entry = await _setup_demo_entry(hass)
        coordinator = entry.runtime_data.coordinators[_subentry_id(entry)]
        coordinator.client.async_get_snapshot = AsyncMock(
            return_value=FelicitySnapshot(
                solar_power_w=1000.0,
                battery_soc=50.0,
                battery_power_w=1000.0,
                grid_power_w=500.0,
                grid_import_power_w=500.0,
                grid_export_power_w=0.0,
                source="demo",
            )
        )
        await coordinator.async_refresh()
        await hass.async_block_till_done()

    for key in ENERGY_KEYS:
        state = hass.states.get(_entity_id(hass, entry, key))
        assert state is not None
        assert float(state.state) >= 0.0

    for key in (
        SENSOR_SOLAR_ENERGY,
        SENSOR_GRID_IMPORT_ENERGY,
        SENSOR_BATTERY_CHARGE_ENERGY,
    ):
        state = hass.states.get(_entity_id(hass, entry, key))
        assert state is not None
        assert float(state.state) > 0.0


@pytest.mark.asyncio
async def test_missing_metric_becomes_unknown_not_zero(hass) -> None:
    entry = await _setup_demo_entry(hass)
    coordinator = entry.runtime_data.coordinators[_subentry_id(entry)]
    coordinator.client.async_get_snapshot = AsyncMock(
        return_value=FelicitySnapshot(
            solar_power_w=42.0,
            battery_soc=None,
            battery_power_w=None,
            grid_power_w=None,
            source="cloud",
        )
    )

    await coordinator.async_refresh()
    await hass.async_block_till_done()

    solar = hass.states.get(_entity_id(hass, entry, SENSOR_SOLAR_GENERATION_POWER))
    soc = hass.states.get(_entity_id(hass, entry, SENSOR_BATTERY_SOC))
    assert solar is not None and float(solar.state) == 42.0
    assert soc is not None and soc.state == "unknown"


@pytest.mark.asyncio
async def test_missing_open_fields_become_unknown_not_zero(hass) -> None:
    """A snapshot without the Open API fields shows unknown, never a zero."""
    entry = await _setup_demo_entry(hass)
    coordinator = entry.runtime_data.coordinators[_subentry_id(entry)]
    coordinator.client.async_get_snapshot = AsyncMock(
        return_value=FelicitySnapshot(solar_power_w=42.0, source="cloud")
    )

    await coordinator.async_refresh()
    await hass.async_block_till_done()

    collector = hass.states.get(_entity_id(hass, entry, SENSOR_COLLECTOR_SN))
    mode = hass.states.get(_entity_id(hass, entry, SENSOR_OPERATED_MODE))
    current = hass.states.get(
        _entity_id(hass, entry, SENSOR_BATTERY_MAX_CHARGED_CURRENT)
    )
    grid = hass.states.get(_entity_id(hass, entry, SENSOR_GRID_POWER))
    assert collector is not None and collector.state == "unknown"
    assert mode is not None and mode.state == "unknown"
    assert current is not None and current.state == "unknown"
    assert grid is not None and grid.attributes["open_grid_power_w"] is None


@pytest.mark.asyncio
async def test_diagnostic_sensors_show_open_api_values(hass) -> None:
    entry = await _setup_demo_entry(hass)

    collector = hass.states.get(_entity_id(hass, entry, SENSOR_COLLECTOR_SN))
    assert collector is not None
    assert collector.state == "DEMO-COLLECTOR-001"
    registry_entry = er.async_get(hass).async_get(collector.entity_id)
    assert registry_entry is not None
    assert registry_entry.entity_category == "diagnostic"

    status = hass.states.get(_entity_id(hass, entry, SENSOR_DEVICE_STATUS))
    assert status is not None and status.state == "normal"

    model = hass.states.get(_entity_id(hass, entry, SENSOR_DEVICE_MODEL))
    assert model is not None and model.state == "IVGM20KLP3G1 (Demo)"

    mode = hass.states.get(_entity_id(hass, entry, SENSOR_OPERATED_MODE))
    assert mode is not None
    assert mode.state == "Zero Export To CT"
    assert mode.attributes["device_class"] == "enum"
    assert set(mode.attributes["options"]) == set(OPERATED_MODE_LABELS.values())

    start = hass.states.get(_entity_id(hass, entry, SENSOR_GRID_AUTO_START_CHARGE_SOC))
    assert start is not None
    assert float(start.state) == 20.0
    assert start.attributes["unit_of_measurement"] == PERCENTAGE

    charge = hass.states.get(
        _entity_id(hass, entry, SENSOR_BATTERY_MAX_CHARGED_CURRENT)
    )
    assert charge is not None
    assert float(charge.state) == 50.0
    assert charge.attributes["unit_of_measurement"] == UnitOfElectricCurrent.AMPERE
    assert charge.attributes["device_class"] == "current"

    # The quirk sensors carry the devicePowerData spec value for comparison.
    grid = hass.states.get(_entity_id(hass, entry, SENSOR_GRID_POWER))
    soc = hass.states.get(_entity_id(hass, entry, SENSOR_BATTERY_SOC))
    assert grid is not None and grid.attributes["open_grid_power_w"] is not None
    assert soc is not None and soc.attributes["open_battery_soc"] is not None


@pytest.mark.asyncio
async def test_last_fault_sensor_records_code_and_meaning(hass) -> None:
    """Customer 2026-12-14: the history must show the code, not just "problem"."""
    entry = await _setup_demo_entry(hass)
    coordinator = entry.runtime_data.coordinators[_subentry_id(entry)]
    coordinator.client.async_get_snapshot = AsyncMock(
        return_value=FelicitySnapshot(
            solar_power_w=42.0,
            source="open_api",
            warnings_available=True,
            warnings=(
                DeviceWarn(
                    device_sn="SN1",
                    name="Inverter voltage fault",
                    kind="F",
                    code="45",
                    reported_at=dt_util.parse_datetime("2026-12-14 15:00:13"),
                ),
                DeviceWarn(
                    device_sn="SN1",
                    name="Older alarm",
                    kind="W",
                    code="12",
                    reported_at=dt_util.parse_datetime("2026-12-13 08:00:00"),
                ),
            ),
        )
    )

    await coordinator.async_refresh()
    await hass.async_block_till_done()

    state = hass.states.get(_entity_id(hass, entry, SENSOR_LAST_FAULT))
    assert state is not None
    assert state.state == "45 · Inverter voltage fault"
    assert state.attributes["fault_code"] == "45"
    assert state.attributes["fault_name"] == "Inverter voltage fault"
    assert state.attributes["fault_type"] == "F"
    assert state.attributes["fault_count"] == 1


@pytest.mark.asyncio
async def test_last_fault_sensor_without_a_fault_is_unknown(hass) -> None:
    entry = await _setup_demo_entry(hass)

    state = hass.states.get(_entity_id(hass, entry, SENSOR_LAST_FAULT))
    assert state is not None
    assert state.state == "unknown"


@pytest.mark.asyncio
async def test_unknown_operated_mode_code_stays_visible(hass) -> None:
    """A mode code outside the spec enum must not break the enum sensor."""
    entry = await _setup_demo_entry(hass)
    coordinator = entry.runtime_data.coordinators[_subentry_id(entry)]
    coordinator.client.async_get_snapshot = AsyncMock(
        return_value=FelicitySnapshot(operated_mode=7, source="cloud")
    )

    await coordinator.async_refresh()
    await hass.async_block_till_done()

    mode = hass.states.get(_entity_id(hass, entry, SENSOR_OPERATED_MODE))
    assert mode is not None
    assert mode.state == "7"
    assert "7" in mode.attributes["options"]


@pytest.mark.asyncio
async def test_cloud_failure_marks_all_sensors_unavailable(hass) -> None:
    entry = await _setup_demo_entry(hass)
    with patch.object(
        DemoFelicityApiClient,
        "async_get_snapshot",
        new=AsyncMock(side_effect=FelicityConnectionError("offline")),
    ):
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=61))
        await hass.async_block_till_done()

    for key in ENTITY_KEYS:
        state = hass.states.get(_entity_id(hass, entry, key))
        assert state is not None
        assert state.state == "unavailable"


@pytest.mark.asyncio
async def test_unload_removes_entities(hass) -> None:
    entry = await _setup_demo_entry(hass)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get(_entity_id(hass, entry, SENSOR_SOLAR_GENERATION_POWER))
    assert state is None or state.state == "unavailable"
