"""End-to-end sensor tests with demo data and failure injection."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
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
    FelicityNoDataError,
    FelicityOpenApiDisabledError,
    FelicitySnapshot,
)
from custom_components.felicity_energy.const import (
    AUTH_MODE_DEMO,
    AUTH_MODE_LOGIN,
    CONF_ACCESS_TOKEN,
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
    SENSOR_SOLAR_MONTH_ENERGY,
)
from custom_components.felicity_energy.entity import sync_device_serial
from custom_components.felicity_energy.open_api import (
    OPERATED_MODE_LABELS,
    DeviceWarn,
)
from custom_components.felicity_energy.sensor import SENSORS, FelicitySensor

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
async def test_plant_device_registers_with_set_identifiers(hass) -> None:
    """The plant device must keep a set of identifiers (no tuple merge error)."""
    entry = await _setup_demo_entry(hass)

    device = dr.async_get(hass).async_get_device(
        identifiers={(DOMAIN, f"{entry.entry_id}:demo:plant")}
    )
    assert device is not None
    assert device.name == "Felicity Demo (plant)"


@pytest.mark.asyncio
async def test_stale_device_serial_is_corrected(hass) -> None:
    """A stale registry serial must be replaced by the one the device reports."""
    entry = await _setup_demo_entry(hass)
    subentry = next(iter(entry.subentries.values()))
    coordinator = entry.runtime_data.coordinators[subentry.subentry_id]
    registry = dr.async_get(hass)
    device = registry.async_get_device(identifiers={(DOMAIN, f"{entry.entry_id}:demo")})
    assert device is not None
    registry.async_update_device(device.id, serial_number="STALE")

    sync_device_serial(hass, entry, subentry, coordinator)

    assert registry.async_get(device.id).serial_number == "DEMO-FELICITY-0001"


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


async def _setup_cloud_entry(
    hass, client, *, entry_id: str, title: str
) -> tuple[MockConfigEntry, bool]:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=title,
        entry_id=entry_id,
        data={CONF_AUTH_MODE: AUTH_MODE_LOGIN, CONF_ACCESS_TOKEN: "test-token"},
        version=5,
        subentries_data=[
            {
                "subentry_type": "plant",
                "data": {
                    "plant_id": "P1",
                    "plant_name": title,
                    "device_sn": "SN1",
                    "device_model": "T-REX-50KHP3G01",
                },
                "title": title,
                "unique_id": "P1",
            }
        ],
    )
    entry.add_to_hass(hass)
    with patch(
        "custom_components.felicity_energy.create_api_client",
        return_value=client,
    ):
        result = await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return entry, result


@pytest.mark.asyncio
async def test_cloud_entry_loads_with_unavailable_entities_when_plant_reports_nothing(
    hass,
) -> None:
    """A plant whose Open API answer has no live values must still load."""
    client = AsyncMock()
    client.async_get_snapshot.side_effect = FelicityNoDataError("no live values")
    client.async_get_plant_totals.return_value = None
    client.async_get_plant_day_energy.return_value = None
    client.async_get_device_energy.return_value = None

    entry, result = await _setup_cloud_entry(
        hass, client, entry_id="cloud-no-data", title="My Home (50K)"
    )

    assert result is True
    assert entry.state is ConfigEntryState.LOADED
    coordinator = entry.runtime_data.coordinators[_subentry_id(entry)]
    assert coordinator.last_update_success is False
    solar = hass.states.get(_entity_id(hass, entry, SENSOR_SOLAR_GENERATION_POWER))
    assert solar is not None
    assert solar.state == "unavailable"

    # When the inverter reports again, the next poll fills the entity in.
    client.async_get_snapshot.side_effect = None
    client.async_get_snapshot.return_value = FelicitySnapshot(solar_power_w=123.0)
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    solar = hass.states.get(_entity_id(hass, entry, SENSOR_SOLAR_GENERATION_POWER))
    assert solar is not None
    assert float(solar.state) == pytest.approx(123.0)


@pytest.mark.asyncio
async def test_cloud_entry_keeps_setup_retry_when_open_api_is_disabled(hass) -> None:
    """A rejected Open API endpoint is a real error, not a quiet no-data state."""
    client = AsyncMock()
    client.async_get_snapshot.side_effect = FelicityOpenApiDisabledError("not enabled")
    client.async_get_plant_totals.return_value = None
    client.async_get_plant_day_energy.return_value = None
    client.async_get_device_energy.return_value = None

    entry, result = await _setup_cloud_entry(
        hass, client, entry_id="cloud-disabled", title="Disabled plant"
    )

    assert result is False
    assert entry.state is ConfigEntryState.SETUP_RETRY


def test_day_and_month_energy_entities_use_total_with_last_reset() -> None:
    """Day/month counters use total+last_reset; power-integration fallback does not."""
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from homeassistant.components.sensor import SensorStateClass

    reset_day = datetime(2026, 12, 28, tzinfo=UTC)
    reset_month = datetime(2026, 12, 1, tzinfo=UTC)
    coordinator = SimpleNamespace(
        data=FelicitySnapshot(
            solar_energy_kwh=10.0,
            solar_energy_month_kwh=300.0,
            energy_reset_day=reset_day,
            energy_reset_month=reset_month,
        )
    )
    subentry = SimpleNamespace(subentry_id="s")

    for key, expected_reset in (
        (SENSOR_SOLAR_ENERGY, reset_day),
        (SENSOR_SOLAR_MONTH_ENERGY, reset_month),
    ):
        description = next(d for d in SENSORS if d.key == key)
        entity = FelicitySensor(coordinator, None, subentry, description)
        assert entity.state_class == SensorStateClass.TOTAL
        assert entity.last_reset == expected_reset

    coordinator.data = FelicitySnapshot(solar_energy_kwh=10.0)
    description = next(d for d in SENSORS if d.key == SENSOR_SOLAR_ENERGY)
    entity = FelicitySensor(coordinator, None, subentry, description)
    assert entity.state_class == SensorStateClass.TOTAL_INCREASING
    assert entity.last_reset is None
