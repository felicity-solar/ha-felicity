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


def test_energy_reset_times_are_local_midnight_boundaries() -> None:
    from datetime import UTC, datetime, timedelta, timezone

    from custom_components.felicity_energy.energy import energy_reset_times

    tz = timezone(timedelta(hours=8))
    day, month = energy_reset_times(tz)
    assert day.utcoffset() == timedelta(0)
    assert month.utcoffset() == timedelta(0)
    local_day = day.astimezone(tz)
    local_month = month.astimezone(tz)
    assert (local_day.hour, local_day.minute, local_day.second) == (0, 0, 0)
    assert (local_month.day, local_month.hour) == (1, 0)
    assert month <= day
    assert day <= datetime.now(UTC)


@pytest.mark.asyncio
async def test_month_counters_survive_a_restart(hass) -> None:
    tracker = EnergyTracker(hass, "month-restart", max_gap_seconds=4000)
    tracker.update_day(
        "2026-12-28",
        {"solar_kwh": 10.0},
        month_values={"solar_month_kwh": 300.0, "home_month_kwh": 600.0},
    )
    await tracker.async_save()

    restored = EnergyTracker(hass, "month-restart", max_gap_seconds=4000)
    await restored.async_load()
    totals = restored.update_day(
        "2026-12-28",
        {"solar_kwh": 14.0},
        month_values={"solar_month_kwh": 304.0, "home_month_kwh": 606.0},
    )

    assert totals.solar_kwh == pytest.approx(14.0)
    assert totals.solar_month_kwh == pytest.approx(304.0)
    assert totals.home_month_kwh == pytest.approx(606.0)


def test_cumulative_counters_derive_day_and_month_deltas(hass) -> None:
    """Older firmware serves lifetime counters; deltas follow local boundaries."""
    tracker = EnergyTracker(hass, "cumulative", max_gap_seconds=4000)

    totals = tracker.update_cumulative("2026-12-28", {"solar_kwh": 1000.0})
    assert totals.solar_kwh == pytest.approx(0.0)
    assert totals.solar_month_kwh == pytest.approx(0.0)

    totals = tracker.update_cumulative("2026-12-28", {"solar_kwh": 1010.0})
    assert totals.solar_kwh == pytest.approx(10.0)
    assert totals.solar_month_kwh == pytest.approx(10.0)

    # The day baseline becomes the last lifetime value before midnight.
    totals = tracker.update_cumulative("2026-12-29", {"solar_kwh": 1015.0})
    assert totals.solar_kwh == pytest.approx(5.0)
    assert totals.solar_month_kwh == pytest.approx(15.0)

    # A new month resets the month baseline, not the day baseline.
    totals = tracker.update_cumulative("2027-01-01", {"solar_kwh": 1020.0})
    assert totals.solar_kwh == pytest.approx(5.0)
    assert totals.solar_month_kwh == pytest.approx(5.0)


@pytest.mark.asyncio
async def test_cumulative_baselines_survive_a_restart(hass) -> None:
    tracker = EnergyTracker(hass, "cumulative-restart", max_gap_seconds=4000)
    tracker.update_cumulative("2026-12-28", {"solar_kwh": 1000.0})
    tracker.update_cumulative("2026-12-28", {"solar_kwh": 1010.0})
    await tracker.async_save()

    restored = EnergyTracker(hass, "cumulative-restart", max_gap_seconds=4000)
    await restored.async_load()
    totals = restored.update_cumulative("2026-12-28", {"solar_kwh": 1022.0})

    assert totals.solar_kwh == pytest.approx(22.0)
    assert totals.solar_month_kwh == pytest.approx(22.0)


@pytest.mark.asyncio
async def test_month_counter_sums_measured_days_without_native_month(hass) -> None:
    tracker = EnergyTracker(hass, "derived-month", max_gap_seconds=4000)
    assert tracker.update_day("2026-12-28", {"solar_kwh": 10.0}).solar_month_kwh == (
        pytest.approx(10.0)
    )
    assert tracker.update_day("2026-12-29", {"solar_kwh": 7.0}).solar_month_kwh == (
        pytest.approx(17.0)
    )
    # The same day's later value replaces its earlier value.
    assert tracker.update_day("2026-12-29", {"solar_kwh": 9.0}).solar_month_kwh == (
        pytest.approx(19.0)
    )
    assert tracker.has_month_values is True

    await tracker.async_save()
    restored = EnergyTracker(hass, "derived-month", max_gap_seconds=4000)
    await restored.async_load()
    totals = restored.update_day("2026-12-29", {"solar_kwh": 11.0})
    assert totals.solar_month_kwh == pytest.approx(21.0)

    # A new month starts its own sum.
    totals = restored.update_day("2027-01-01", {"solar_kwh": 3.0})
    assert totals.solar_month_kwh == pytest.approx(3.0)


@pytest.mark.asyncio
async def test_partial_native_month_accumulates_missing_channels(hass) -> None:
    """Channels without a native month counter are summed from their days."""
    tracker = EnergyTracker(hass, "partial-month", max_gap_seconds=4000)
    totals = tracker.update_day(
        "2026-12-28",
        {"solar_kwh": 10.0, "home_kwh": 4.0},
        month_values={"solar_month_kwh": 300.0},
    )
    assert totals.solar_month_kwh == pytest.approx(300.0)
    assert totals.home_month_kwh == pytest.approx(4.0)

    totals = tracker.update_day(
        "2026-12-29",
        {"solar_kwh": 7.0, "home_kwh": 5.0},
        month_values={"solar_month_kwh": 307.0},
    )
    assert totals.solar_month_kwh == pytest.approx(307.0)
    assert totals.home_month_kwh == pytest.approx(9.0)


@pytest.mark.asyncio
async def test_home_month_derived_from_lifetime_counter(hass) -> None:
    """A corrupt HomeLoad month register falls back to the lifetime counter."""
    tracker = EnergyTracker(hass, "home-lifetime-month", max_gap_seconds=4000)
    totals = tracker.update_day("2026-12-28", {"home_kwh": 4.0}, home_total=1000.0)
    # First reading of the month has no earlier baseline: month starts at 0.
    assert totals.home_month_kwh == pytest.approx(0.0)

    totals = tracker.update_day("2026-12-29", {"home_kwh": 7.0}, home_total=1100.0)
    assert totals.home_month_kwh == pytest.approx(100.0)

    await tracker.async_save()
    restored = EnergyTracker(hass, "home-lifetime-month", max_gap_seconds=4000)
    await restored.async_load()
    totals = restored.update_day("2026-12-29", {"home_kwh": 8.0}, home_total=1110.0)
    assert totals.home_month_kwh == pytest.approx(110.0)

    # A native month value takes precedence over the lifetime derivation.
    totals = restored.update_day(
        "2026-12-29",
        {"home_kwh": 8.0},
        month_values={"home_month_kwh": 500.0},
        home_total=1110.0,
    )
    assert totals.home_month_kwh == pytest.approx(500.0)

    # A new month uses the last lifetime value before the boundary as baseline.
    totals = restored.update_day("2027-01-01", {"home_kwh": 1.0}, home_total=1120.0)
    assert totals.home_month_kwh == pytest.approx(10.0)
