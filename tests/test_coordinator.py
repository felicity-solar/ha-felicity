"""Coordinator behaviour on cloud failures."""

from __future__ import annotations

from datetime import timedelta
from types import MappingProxyType
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import ConfigSubentry
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import UpdateFailed
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.felicity_energy.api_cloud import (
    FelicityApiError,
    FelicityAuthError,
    FelicityConnectionError,
    FelicityNoDataError,
    FelicitySnapshot,
)
from custom_components.felicity_energy.const import AUTH_MODE_DEMO, DOMAIN
from custom_components.felicity_energy.coordinator import (
    FelicityDataUpdateCoordinator,
)
from custom_components.felicity_energy.energy import EnergyTracker


def _coordinator(
    hass, client, *, max_gap_seconds: int = 300
) -> FelicityDataUpdateCoordinator:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Felicity Test",
        entry_id="coordinator-test",
    )
    subentry = ConfigSubentry(
        data=MappingProxyType({"plant_id": "P1", "device_sn": "SN1"}),
        subentry_type="plant",
        title="P1",
        unique_id="P1",
    )
    tracker = EnergyTracker(
        hass, f"{entry.entry_id}_P1", max_gap_seconds=max_gap_seconds
    )
    # The plant energy record is optional: tests that do not set it must see
    # "none available" instead of an auto-created AsyncMock.
    client.async_get_plant_day_energy.return_value = None
    return FelicityDataUpdateCoordinator(
        hass, entry, subentry, client, timedelta(seconds=60), tracker
    )


@pytest.mark.asyncio
async def test_snapshot_is_returned(hass) -> None:
    expected = FelicitySnapshot(solar_power_w=123)
    client = AsyncMock()
    client.async_get_snapshot.return_value = expected
    # No day-counter records: the counters come from integrating the power.
    client.async_get_device_energy.return_value = None
    coordinator = _coordinator(hass, client)

    result = await coordinator._async_update_data()
    assert result.solar_power_w == 123
    assert result.solar_energy_kwh == 0.0
    assert result.grid_import_energy_kwh == 0.0


@pytest.mark.asyncio
async def test_plant_totals_are_attached_to_the_snapshot(hass) -> None:
    """The plant page reads the summed values, the device page does not."""
    from custom_components.felicity_energy.open_api import PlantTotals

    client = AsyncMock()
    client.async_get_snapshot.return_value = FelicitySnapshot(solar_power_w=1000.0)
    client.async_get_device_energy.return_value = None
    client.async_get_plant_totals.return_value = PlantTotals(
        solar_power_w=2100.0,
        grid_power_w=-1600.0,
        battery_power_w=-1600.0,
        home_power_w=17900.0,
        battery_soc=100.0,
    )
    coordinator = _coordinator(hass, client)

    result = await coordinator._async_update_data()

    assert result.plant_solar_power_w == pytest.approx(2100.0)
    assert result.plant_home_power_w == pytest.approx(17900.0)
    assert result.solar_power_w == pytest.approx(1000.0)
    assert coordinator._plant_totals_at > 0


@pytest.mark.asyncio
async def test_device_day_counters_are_preferred(hass) -> None:
    """The API's day totals feed the counters when the endpoint answers."""
    from custom_components.felicity_energy.open_api import DeviceEnergy

    client = AsyncMock()
    client.async_get_snapshot.return_value = FelicitySnapshot(solar_power_w=1000.0)
    client.async_get_device_energy.return_value = DeviceEnergy(
        day="2026-11-20", solar_kwh=10.0, home_kwh=20.0
    )
    coordinator = _coordinator(hass, client)
    coordinator._energy_api = None

    first = await coordinator._async_update_data()
    assert first.solar_energy_kwh == pytest.approx(10.0)
    assert first.energy_reset_day is not None
    # Without native month registers the month counter sums the measured day.
    assert first.solar_energy_month_kwh == pytest.approx(10.0)
    assert first.energy_reset_month is not None

    client.async_get_device_energy.return_value = DeviceEnergy(
        day="2026-11-20", solar_kwh=14.0, home_kwh=26.0
    )
    second = await coordinator._async_update_data()

    assert second.solar_energy_kwh == pytest.approx(14.0)
    assert second.home_energy_kwh == pytest.approx(26.0)


@pytest.mark.asyncio
async def test_plant_day_counters_win_over_the_device_counters(hass) -> None:
    """Customer report 2026-12-14: the plant page must show all inverters."""
    from custom_components.felicity_energy.open_api import DeviceEnergy

    client = AsyncMock()
    client.async_get_snapshot.return_value = FelicitySnapshot(solar_power_w=1000.0)
    coordinator = _coordinator(hass, client)
    # Set after _coordinator: the helper pre-populates the call with None.
    client.async_get_plant_day_energy.return_value = DeviceEnergy(
        day="2026-12-14", solar_kwh=87.5, home_kwh=347.1
    )
    client.async_get_device_energy.return_value = DeviceEnergy(
        day="2026-12-14", solar_kwh=46.1, home_kwh=346.9
    )
    coordinator._energy_api = None

    result = await coordinator._async_update_data()

    assert result.solar_energy_kwh == pytest.approx(87.5)
    assert result.home_energy_kwh == pytest.approx(347.1)
    client.async_get_device_energy.assert_not_awaited()


@pytest.mark.asyncio
async def test_plant_energy_falls_back_to_the_device_record(hass) -> None:
    """A plant without a plant-wide record keeps the device counters."""
    from custom_components.felicity_energy.open_api import DeviceEnergy

    client = AsyncMock()
    client.async_get_snapshot.return_value = FelicitySnapshot(solar_power_w=1000.0)
    client.async_get_plant_day_energy.return_value = None
    client.async_get_device_energy.return_value = DeviceEnergy(
        day="2026-12-14", solar_kwh=46.1
    )
    coordinator = _coordinator(hass, client)
    coordinator._energy_api = None

    result = await coordinator._async_update_data()

    assert result.solar_energy_kwh == pytest.approx(46.1)


@pytest.mark.asyncio
async def test_missing_energy_endpoint_falls_back_to_power(hass) -> None:
    """Accounts without the energy endpoint keep the power integration."""
    client = AsyncMock()
    client.async_get_snapshot.return_value = FelicitySnapshot(solar_power_w=1000.0)
    client.async_get_device_energy.side_effect = FelicityApiError("no permission")
    coordinator = _coordinator(hass, client, max_gap_seconds=4000)
    coordinator._energy_api = None

    with patch(
        "custom_components.felicity_energy.energy.time",
        side_effect=[1000.0, 4600.0],
    ):
        await coordinator._async_update_data()
        result = await coordinator._async_update_data()

    assert result.solar_energy_kwh == pytest.approx(1.0)
    assert coordinator._energy_api is False


@pytest.mark.asyncio
async def test_energy_is_integrated_between_updates(hass) -> None:
    client = AsyncMock()
    client.async_get_snapshot.side_effect = [
        FelicitySnapshot(
            solar_power_w=1000.0,
            grid_import_power_w=500.0,
            grid_export_power_w=0.0,
            battery_power_w=1000.0,
        ),
        FelicitySnapshot(
            solar_power_w=1000.0,
            grid_import_power_w=500.0,
            grid_export_power_w=0.0,
            battery_power_w=1000.0,
        ),
    ]
    client.async_get_device_energy.return_value = None
    coordinator = _coordinator(hass, client, max_gap_seconds=4000)

    with patch(
        "custom_components.felicity_energy.energy.time",
        side_effect=[1000.0, 4600.0],
    ):
        first = await coordinator._async_update_data()
        second = await coordinator._async_update_data()

    assert first.solar_energy_kwh == 0.0
    assert second.solar_energy_kwh == pytest.approx(1.0)
    assert second.grid_import_energy_kwh == pytest.approx(0.5)
    assert second.battery_charge_energy_kwh == pytest.approx(1.0)
    assert second.battery_discharge_energy_kwh == pytest.approx(0.0)


@pytest.mark.asyncio
async def test_auth_error_starts_reauth(hass) -> None:
    client = AsyncMock()
    client.async_get_snapshot.side_effect = FelicityAuthError("expired")
    coordinator = _coordinator(hass, client)

    with pytest.raises(ConfigEntryAuthFailed):
        await coordinator._async_update_data()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [
        FelicityConnectionError("offline"),
        FelicityApiError("bad gateway"),
        FelicityNoDataError("no values"),
        TimeoutError("slow"),
    ],
)
async def test_polling_failure_marks_update_failed(hass, error) -> None:
    client = AsyncMock()
    client.async_get_snapshot.side_effect = error
    coordinator = _coordinator(hass, client)

    with pytest.raises(UpdateFailed):
        await coordinator._async_update_data()


@pytest.mark.asyncio
async def test_unexpected_error_is_wrapped(hass) -> None:
    client = AsyncMock()
    client.async_get_snapshot.side_effect = RuntimeError("boom")
    coordinator = _coordinator(hass, client)

    with pytest.raises(UpdateFailed, match="Unexpected"):
        await coordinator._async_update_data()


@pytest.mark.asyncio
async def test_month_counters_and_reset_boundaries(hass) -> None:
    """Native day/month counters carry last_reset; integration fallback does not."""
    from custom_components.felicity_energy.open_api import DeviceEnergy

    client = AsyncMock()
    client.async_get_snapshot.return_value = FelicitySnapshot(solar_power_w=1000.0)
    client.async_get_device_energy.return_value = DeviceEnergy(
        day="2026-12-28",
        solar_kwh=10.0,
        home_kwh=20.0,
        solar_month_kwh=300.0,
        home_month_kwh=600.0,
    )
    coordinator = _coordinator(hass, client)
    coordinator._energy_api = None

    result = await coordinator._async_update_data()
    assert result.solar_energy_month_kwh == pytest.approx(300.0)
    assert result.home_energy_month_kwh == pytest.approx(600.0)
    assert result.energy_reset_day is not None
    assert result.energy_reset_month is not None
    assert result.energy_reset_month <= result.energy_reset_day

    # Fallback power integration produces cumulative totals without last_reset.
    coordinator._energy_api = False
    fallback = await coordinator._async_update_data()
    assert fallback.energy_reset_day is None
    assert fallback.energy_reset_month is None


async def test_refused_native_registers_are_not_replaced_with_integrated_energy(
    hass,
) -> None:
    """A profile requiring native counters shows unknown instead of substitutes."""
    from custom_components.felicity_energy.provider import DeviceCapabilities

    class _NativeOnlyProvider:
        source = "modbus"

        def capabilities_for(self, ref) -> DeviceCapabilities:
            return DeviceCapabilities(native_energy=True)

        async def async_get_snapshot(self, ref) -> FelicitySnapshot:
            return FelicitySnapshot(solar_power_w=1000.0)

        async def async_get_plant_totals(self, plant_id):
            return None

        async_get_plant_day_energy = AsyncMock(return_value=None)

        async def async_get_device_energy(self, ref):
            return None

    coordinator = _coordinator(hass, _NativeOnlyProvider())

    result = await coordinator._async_update_data()

    assert result.solar_energy_kwh is None
    assert result.home_energy_kwh is None
    assert result.solar_energy_month_kwh is None
    assert result.home_energy_month_kwh is None
    assert result.energy_reset_day is None
    assert result.energy_reset_month is None


async def test_cumulative_energy_source_derives_day_and_month_counters(
    hass,
) -> None:
    """Lifetime registers still produce day/month counters with last_reset."""
    from custom_components.felicity_energy.open_api import DeviceEnergy

    class _CumulativeProvider:
        source = "modbus"

        def capabilities_for(self, ref):
            from custom_components.felicity_energy.provider import DeviceCapabilities

            return DeviceCapabilities(native_energy=True)

        async def async_get_snapshot(self, ref) -> FelicitySnapshot:
            return FelicitySnapshot(solar_power_w=1000.0)

        async def async_get_plant_totals(self, plant_id):
            return None

        async_get_plant_day_energy = AsyncMock(return_value=None)

        async def async_get_device_energy(self, ref):
            return DeviceEnergy(
                day="2026-12-29",
                cumulative=True,
                solar_kwh=1000.0,
                home_kwh=500.0,
            )

    coordinator = _coordinator(hass, _CumulativeProvider())

    first = await coordinator._async_update_data()
    assert first.solar_energy_kwh == pytest.approx(0.0)
    assert first.solar_energy_month_kwh == pytest.approx(0.0)
    assert first.energy_reset_day is not None
    assert first.energy_reset_month is not None

    coordinator._async_get_device_energy = AsyncMock(
        return_value=DeviceEnergy(
            day="2026-12-29",
            cumulative=True,
            solar_kwh=1012.0,
            home_kwh=505.0,
        )
    )
    second = await coordinator._async_update_data()
    assert second.solar_energy_kwh == pytest.approx(12.0)
    assert second.solar_energy_month_kwh == pytest.approx(12.0)
    assert second.home_energy_kwh == pytest.approx(5.0)
    assert second.home_energy_month_kwh == pytest.approx(5.0)


def test_demo_mode_constant_is_stable() -> None:
    assert AUTH_MODE_DEMO == "demo"
