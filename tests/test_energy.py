"""Tests for the persistent energy integrator."""

from __future__ import annotations

import pytest

from custom_components.felicity_energy.api_cloud import FelicitySnapshot
from custom_components.felicity_energy.energy import EnergyTracker


def _snapshot(**values) -> FelicitySnapshot:
    return FelicitySnapshot(**values)


@pytest.mark.asyncio
async def test_first_update_sets_baseline(hass) -> None:
    tracker = EnergyTracker(hass, "energy-baseline")
    totals = tracker.update(
        _snapshot(solar_power_w=1000.0, grid_import_power_w=500.0),
        now=1000.0,
    )

    assert totals.solar_kwh == 0.0
    assert totals.grid_import_kwh == 0.0


@pytest.mark.asyncio
async def test_solar_and_grid_are_integrated(hass) -> None:
    tracker = EnergyTracker(hass, "energy-solar", max_gap_seconds=4000)
    tracker.update(
        _snapshot(
            solar_power_w=1000.0,
            grid_import_power_w=500.0,
            grid_export_power_w=0.0,
        ),
        now=1000.0,
    )
    totals = tracker.update(
        _snapshot(
            solar_power_w=1000.0,
            grid_import_power_w=500.0,
            grid_export_power_w=0.0,
        ),
        now=4600.0,
    )

    assert totals.solar_kwh == pytest.approx(1.0)
    assert totals.grid_import_kwh == pytest.approx(0.5)
    assert totals.grid_export_kwh == 0.0


@pytest.mark.asyncio
async def test_grid_export_and_battery_split(hass) -> None:
    tracker = EnergyTracker(hass, "energy-split", max_gap_seconds=4000)
    tracker.update(
        _snapshot(
            grid_import_power_w=0.0,
            grid_export_power_w=1000.0,
            battery_power_w=1000.0,
        ),
        now=1000.0,
    )
    totals = tracker.update(
        _snapshot(
            grid_import_power_w=0.0,
            grid_export_power_w=1000.0,
            battery_power_w=-1000.0,
        ),
        now=4600.0,
    )

    assert totals.grid_export_kwh == pytest.approx(1.0)
    assert totals.grid_import_kwh == 0.0
    assert totals.battery_charge_kwh == pytest.approx(0.5)
    assert totals.battery_discharge_kwh == pytest.approx(0.5)


@pytest.mark.asyncio
async def test_long_gap_is_not_extrapolated(hass) -> None:
    tracker = EnergyTracker(hass, "energy-gap", max_gap_seconds=300)
    tracker.update(_snapshot(solar_power_w=1000.0), now=1000.0)
    totals = tracker.update(_snapshot(solar_power_w=1000.0), now=2000.0)

    assert totals.solar_kwh == 0.0


@pytest.mark.asyncio
async def test_missing_value_pauses_integration(hass) -> None:
    tracker = EnergyTracker(hass, "energy-missing", max_gap_seconds=4000)
    tracker.update(_snapshot(solar_power_w=1000.0), now=1000.0)
    tracker.update(_snapshot(solar_power_w=None), now=4600.0)
    tracker.update(_snapshot(solar_power_w=1000.0), now=8200.0)

    # The first interval had no current value, the second had no previous
    # value, so nothing was integrated.
    assert tracker.totals.solar_kwh == 0.0


@pytest.mark.asyncio
async def test_totals_survive_a_restart(hass) -> None:
    tracker = EnergyTracker(hass, "energy-persist", max_gap_seconds=4000)
    sample = _snapshot(solar_power_w=1000.0, grid_power_w=0.0, battery_power_w=0.0)
    tracker.update(sample, now=1000.0)
    tracker.update(sample, now=4600.0)
    await tracker.async_save()

    restored = EnergyTracker(hass, "energy-persist", max_gap_seconds=4000)
    await restored.async_load()

    assert restored.totals.solar_kwh == pytest.approx(1.0)
    assert restored.totals.grid_import_kwh == 0.0
    assert restored.totals.home_kwh == pytest.approx(1.0)
    # The restored baselines continue the same interval instead of restarting.
    totals = restored.update(sample, now=8200.0)
    assert totals.home_kwh == pytest.approx(2.0)


@pytest.mark.asyncio
async def test_totals_from_an_older_data_source_are_discarded(hass) -> None:
    """0.13.6 switched the power source; old, inflated totals must not continue."""
    from homeassistant.helpers.storage import Store

    from custom_components.felicity_energy.energy import DATA_EPOCH, STORAGE_VERSION

    store = Store(
        hass,
        STORAGE_VERSION,
        "felicity_energy.energy-epoch.energy",
        atomic_writes=True,
    )
    await store.async_save(
        {
            "data_epoch": DATA_EPOCH - 1,
            "totals": {"solar_kwh": 412.0, "home_kwh": 300.0},
            "last_at": 1000.0,
            "last_solar_w": 32000.0,
        }
    )

    tracker = EnergyTracker(hass, "energy-epoch", max_gap_seconds=4000)
    await tracker.async_load()

    assert tracker.totals.solar_kwh == 0.0
    assert tracker.totals.home_kwh == 0.0

    # The next save stamps the current epoch, so a reload keeps the new totals.
    tracker.update(_snapshot(solar_power_w=1000.0), now=2000.0)
    tracker.update(_snapshot(solar_power_w=1000.0), now=5600.0)
    await tracker.async_save()

    restored = EnergyTracker(hass, "energy-epoch", max_gap_seconds=4000)
    await restored.async_load()
    assert restored.totals.solar_kwh == pytest.approx(1.0)


def test_day_counters_follow_the_api_and_survive_midnight(hass) -> None:
    """deviceDataEnergy returns the day's running total, not deltas."""
    tracker = EnergyTracker(hass, "day-counters", max_gap_seconds=4000)

    # The counter mirrors the device's day total.
    totals = tracker.update_day("2026-11-20", {"solar_kwh": 5.0})
    assert totals.solar_kwh == pytest.approx(5.0)

    totals = tracker.update_day("2026-11-20", {"solar_kwh": 8.0})
    assert totals.solar_kwh == pytest.approx(8.0)

    # Midnight: the new day starts again at its own value.
    totals = tracker.update_day("2026-11-21", {"solar_kwh": 2.0})
    assert totals.solar_kwh == pytest.approx(2.0)

    totals = tracker.update_day("2026-11-21", {"solar_kwh": 4.0})
    assert totals.solar_kwh == pytest.approx(4.0)


@pytest.mark.asyncio
async def test_day_counters_survive_a_restart(hass) -> None:
    tracker = EnergyTracker(hass, "day-restart", max_gap_seconds=4000)
    tracker.update_day("2026-11-20", {"solar_kwh": 5.0})
    tracker.update_day("2026-11-20", {"solar_kwh": 9.0})
    await tracker.async_save()

    restored = EnergyTracker(hass, "day-restart", max_gap_seconds=4000)
    await restored.async_load()
    totals = restored.update_day("2026-11-20", {"solar_kwh": 11.0})

    assert totals.solar_kwh == pytest.approx(11.0)


@pytest.mark.asyncio
async def test_remove_deletes_stored_totals(hass) -> None:
    tracker = EnergyTracker(hass, "energy-remove", max_gap_seconds=4000)
    tracker.update(_snapshot(solar_power_w=1000.0), now=1000.0)
    tracker.update(_snapshot(solar_power_w=1000.0), now=4600.0)
    await tracker.async_save()

    await EnergyTracker.async_remove(hass, "energy-remove")

    restored = EnergyTracker(hass, "energy-remove", max_gap_seconds=4000)
    await restored.async_load()
    assert restored.totals.solar_kwh == 0.0


@pytest.mark.asyncio
async def test_home_consumption_is_derived_from_the_balance(hass) -> None:
    """PV + grid - battery is the household load."""
    tracker = EnergyTracker(hass, "energy-home", max_gap_seconds=4000)
    snapshot = _snapshot(
        solar_power_w=4000.0,
        grid_power_w=-1000.0,  # exporting 1 kW
        battery_power_w=1000.0,  # charging 1 kW
    )
    tracker.update(snapshot, now=1000.0)
    totals = tracker.update(snapshot, now=4600.0)

    assert totals.home_kwh == pytest.approx(2.0)


@pytest.mark.asyncio
async def test_home_consumption_uses_physical_channels(hass) -> None:
    """The display sign convention must not invert the household energy."""
    tracker = EnergyTracker(hass, "energy-home-sign", max_gap_seconds=4000)
    snapshot = _snapshot(
        solar_power_w=4000.0,
        # Display shows positive because the user picked "positive = export".
        grid_power_w=1000.0,
        grid_import_power_w=0.0,
        grid_export_power_w=1000.0,
        battery_power_w=1000.0,
    )
    tracker.update(snapshot, now=1000.0)
    totals = tracker.update(snapshot, now=4600.0)

    # 4 kW PV - 1 kW export - 1 kW charging = 2 kW household load.
    assert totals.home_kwh == pytest.approx(2.0)


@pytest.mark.asyncio
async def test_home_consumption_pauses_when_a_channel_is_missing(hass) -> None:
    """A missing component pauses the channel; the gap adds nothing."""
    tracker = EnergyTracker(hass, "energy-home-missing", max_gap_seconds=4000)
    complete = _snapshot(solar_power_w=1000.0, grid_power_w=0.0, battery_power_w=0.0)
    incomplete = _snapshot(solar_power_w=1000.0, grid_power_w=None, battery_power_w=0.0)

    tracker.update(complete, now=1000.0)  # baseline
    first = tracker.update(complete, now=4600.0)  # 1 h at 1 kW -> 1 kWh
    assert first.home_kwh == pytest.approx(1.0)

    gap = tracker.update(incomplete, now=8200.0)  # grid missing: no contribution
    assert gap.home_kwh == pytest.approx(1.0)
    # The gap leaves no baseline, so the interval after it contributes nothing
    # either - the old value is never extrapolated.
    after_gap = tracker.update(complete, now=11800.0)
    assert after_gap.home_kwh == pytest.approx(1.0)

    resumed = tracker.update(complete, now=15400.0)
    assert resumed.home_kwh == pytest.approx(2.0)
    # Solar keeps running through the gap because that channel stayed valid.
    assert resumed.solar_kwh == pytest.approx(4.0)
