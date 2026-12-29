"""Offline tests for Modbus plant aggregation and per-device energy (P3)."""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from custom_components.felicity_energy.const import (
    CONF_MODBUS_GRID_SOURCE,
    CONF_MODBUS_HOME_SOURCE,
    CONF_MODBUS_SOC_SOURCE,
)
from custom_components.felicity_energy.coordinator import (
    FelicityDataUpdateCoordinator,
)
from custom_components.felicity_energy.device_ref import DeviceRef
from custom_components.felicity_energy.energy import EnergyTracker
from custom_components.felicity_energy.models import FelicitySnapshot
from custom_components.felicity_energy.plant_coordinator import (
    FelicityPlantCoordinator,
)
from custom_components.felicity_energy.provider import DeviceCapabilities


class FakeStore:
    data: dict[str, object] = {}

    def __init__(
        self, hass: object, version: int, key: str, *, atomic_writes: bool = False
    ) -> None:
        self.key = key

    async def async_load(self) -> object:
        return self.data.get(self.key)

    async def async_save(self, data: object) -> None:
        self.data[self.key] = data

    async def async_remove(self) -> None:
        self.data.pop(self.key, None)


class FakeProvider:
    source = "modbus"

    def __init__(self, snapshot: FelicitySnapshot) -> None:
        self.snapshot = snapshot

    def capabilities_for(self, ref: DeviceRef) -> DeviceCapabilities:
        return DeviceCapabilities(
            native_energy=False,
            supports_writes=False,
            supports_plant_totals=True,
        )

    async def async_get_snapshot(self, ref: DeviceRef) -> FelicitySnapshot:
        return self.snapshot

    async def async_get_plant_totals(self, plant_id: str) -> None:
        return None

    async def async_get_device_energy(self, ref: DeviceRef) -> None:
        return None


def make_subentry(**data: object) -> SimpleNamespace:
    return SimpleNamespace(
        subentry_id="plant-1",
        title="Plant A",
        data={"plant_id": "p1", **data},
    )


def make_ref(device_key: str) -> DeviceRef:
    return DeviceRef("p1", device_key, "hub", int(device_key[-1]), "v1", None)


def make_tracker(monkeypatch: pytest.MonkeyPatch, device_key: str) -> EnergyTracker:
    monkeypatch.setattr("custom_components.felicity_energy.energy.Store", FakeStore)
    # Production passes ``f"{entry.entry_id}_{device_key}"`` as the tracker id.
    return EnergyTracker(MagicMock(), f"entry-1_{device_key}")


@pytest.mark.asyncio
async def test_device_coordinator_uses_provider_and_tracks_energy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    FakeStore.data = {}
    snapshot = FelicitySnapshot(
        source="modbus", solar_power_w=1000.0, grid_import_power_w=500.0
    )
    coordinator = FelicityDataUpdateCoordinator(
        MagicMock(),
        MagicMock(),
        make_subentry(),
        FakeProvider(snapshot),
        timedelta(seconds=60),
        make_tracker(monkeypatch, "device-1"),
        ref=make_ref("device-1"),
    )

    result = await coordinator._async_update_data()
    assert result.source == "modbus"
    assert result.solar_power_w == 1000.0
    assert result.solar_energy_kwh == 0.0
    assert coordinator.source == "modbus"
    assert coordinator.capabilities.native_energy is False


def make_device_coordinator(
    snapshot: FelicitySnapshot | None, *, success: bool = True
) -> SimpleNamespace:
    return SimpleNamespace(
        plant_id="p1",
        last_update_success=success,
        data=snapshot,
    )


@pytest.mark.asyncio
async def test_plant_aggregates_sums_and_selected_sources() -> None:
    devices = {
        "device-1": make_device_coordinator(
            FelicitySnapshot(
                solar_power_w=1000.0,
                battery_power_w=200.0,
                grid_power_w=1500.0,
                home_power_w=900.0,
                battery_soc=70.0,
            )
        ),
        "device-2": make_device_coordinator(
            FelicitySnapshot(
                solar_power_w=500.0,
                battery_power_w=-100.0,
                grid_power_w=-800.0,
                home_power_w=300.0,
                battery_soc=40.0,
            )
        ),
    }
    coordinator = FelicityPlantCoordinator(
        MagicMock(),
        MagicMock(),
        make_subentry(
            **{
                CONF_MODBUS_GRID_SOURCE: "device-1",
                CONF_MODBUS_HOME_SOURCE: "device-2",
                CONF_MODBUS_SOC_SOURCE: "device-1",
            }
        ),
        devices,
        timedelta(seconds=60),
    )

    result = await coordinator._async_update_data()
    assert result.source == "modbus"
    assert result.plant_solar_power_w == 1500.0
    assert result.plant_battery_power_w == 100.0
    assert result.plant_grid_power_w == 1500.0
    assert result.plant_home_power_w == 300.0
    assert result.plant_battery_soc == 70.0


@pytest.mark.asyncio
async def test_single_device_without_source_selection_populates_plant_values() -> None:
    """A one-inverter local TCP plant has no ambiguity to resolve."""
    devices = {
        "device-1": make_device_coordinator(
            FelicitySnapshot(
                solar_power_w=1000.0,
                battery_power_w=200.0,
                grid_power_w=1500.0,
                home_power_w=900.0,
                battery_soc=70.0,
            )
        )
    }
    coordinator = FelicityPlantCoordinator(
        MagicMock(),
        MagicMock(),
        make_subentry(),
        devices,
        timedelta(seconds=60),
    )

    result = await coordinator._async_update_data()
    assert result.plant_solar_power_w == 1000.0
    assert result.plant_battery_power_w == 200.0
    assert result.plant_grid_power_w == 1500.0
    assert result.plant_home_power_w == 900.0
    assert result.plant_battery_soc == 70.0


@pytest.mark.asyncio
async def test_multiple_devices_without_source_selection_stay_unknown() -> None:
    """Without a source reference a multi-inverter plant must not guess."""
    devices = {
        "device-1": make_device_coordinator(
            FelicitySnapshot(
                solar_power_w=1000.0,
                battery_power_w=200.0,
                grid_power_w=1500.0,
                home_power_w=900.0,
                battery_soc=70.0,
            )
        ),
        "device-2": make_device_coordinator(
            FelicitySnapshot(
                solar_power_w=500.0,
                battery_power_w=-100.0,
                grid_power_w=-800.0,
                home_power_w=300.0,
                battery_soc=40.0,
            )
        ),
    }
    coordinator = FelicityPlantCoordinator(
        MagicMock(),
        MagicMock(),
        make_subentry(),
        devices,
        timedelta(seconds=60),
    )

    result = await coordinator._async_update_data()
    assert result.plant_solar_power_w == 1500.0
    assert result.plant_battery_power_w == 100.0
    assert result.plant_grid_power_w is None
    assert result.plant_home_power_w is None
    assert result.plant_battery_soc is None


@pytest.mark.asyncio
async def test_partial_failure_makes_affected_plant_fields_unknown() -> None:
    devices = {
        "device-1": make_device_coordinator(
            FelicitySnapshot(
                solar_power_w=1000.0,
                battery_power_w=200.0,
                grid_power_w=1500.0,
                home_power_w=900.0,
                battery_soc=70.0,
            )
        ),
        "device-2": make_device_coordinator(None, success=False),
    }
    coordinator = FelicityPlantCoordinator(
        MagicMock(),
        MagicMock(),
        make_subentry(
            **{
                CONF_MODBUS_GRID_SOURCE: "device-1",
                CONF_MODBUS_HOME_SOURCE: "device-2",
                CONF_MODBUS_SOC_SOURCE: "device-1",
            }
        ),
        devices,
        timedelta(seconds=60),
    )

    result = await coordinator._async_update_data()
    assert result.plant_solar_power_w is None
    assert result.plant_battery_power_w is None
    assert result.plant_grid_power_w == 1500.0
    assert result.plant_home_power_w is None
    assert result.has_any_plant_value is True


@pytest.mark.asyncio
async def test_all_devices_failed_makes_plant_unavailable() -> None:
    from homeassistant.helpers.update_coordinator import UpdateFailed

    devices = {
        "device-1": make_device_coordinator(None, success=False),
        "device-2": make_device_coordinator(None, success=False),
    }
    coordinator = FelicityPlantCoordinator(
        MagicMock(),
        MagicMock(),
        make_subentry(),
        devices,
        timedelta(seconds=60),
    )

    with pytest.raises(UpdateFailed, match="No usable Modbus device"):
        await coordinator._async_update_data()


@pytest.mark.asyncio
async def test_energy_storage_is_separate_per_device(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from custom_components.felicity_energy.energy import EnergyTracker

    FakeStore.data = {}
    first = make_tracker(monkeypatch, "device-1")
    second = make_tracker(monkeypatch, "device-2")
    snapshot = FelicitySnapshot(solar_power_w=4000.0, battery_power_w=0.0)
    first.update(snapshot, now=1000.0)
    second.update(snapshot, now=1000.0)
    await first.async_save()
    await second.async_save()

    assert set(FakeStore.data) == {
        "felicity_energy.entry-1_device-1.energy",
        "felicity_energy.entry-1_device-2.energy",
    }

    await EnergyTracker.async_remove(MagicMock(), "entry-1_device-1")
    assert "felicity_energy.entry-1_device-1.energy" not in FakeStore.data
    assert "felicity_energy.entry-1_device-2.energy" in FakeStore.data
