"""Persistent energy totals derived from the Felicity power sensors.

The Felicity Cloud reports instantaneous power, not cumulative energy.  Home
Assistant's Energy Dashboard needs energy sensors in kWh, so the coordinator
integrates the power values over time with the trapezoidal rule and persists
the totals in the config entry's storage.

Rules:

* A missing power value never contributes energy.  The baseline is reset for
  that metric and integration resumes on the next usable sample.
* A gap larger than ``max_gap_seconds`` is treated as an outage.  The old
  power value is not extrapolated over the gap, so a long Home Assistant
  downtime cannot fabricate energy.
* Battery power is integrated as two positive channels: charging and
  discharging.  Grid power is integrated from the normalized import/export
  fields, independent of the user's display sign convention.
* Household consumption is integrated from `solar + grid - battery`, which is
  only computed when all three power values are present.  A missing value
  pauses the channel instead of producing a plausible-looking number.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from time import time
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .api_cloud import FelicitySnapshot
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1
# Bumped when the power source changes in a way that makes the stored
# totals invalid. 2 = 0.13.6 switched from the plant aggregate to the device
# values, 3 = 0.13.9 switched to the device's day counters (deviceDataEnergy),
# 4 = 0.13.11 corrected the battery fields (no bat2ChartEnergy/batDis2Energy),
# 5 = 0.13.12 re-runs the reset so the statistics are really cleared,
# 6 = 0.13.14 clears the statistics that the offset counters wrote.
# Older totals from another source must not be continued.
DATA_EPOCH = 6
DEFAULT_MAX_GAP_SECONDS = 300


@dataclass(slots=True)
class EnergyTotals:
    """Cumulative energy values in kWh."""

    solar_kwh: float = 0.0
    grid_import_kwh: float = 0.0
    grid_export_kwh: float = 0.0
    battery_charge_kwh: float = 0.0
    battery_discharge_kwh: float = 0.0
    home_kwh: float = 0.0


@dataclass(slots=True)
class _EnergyState:
    """Mutable integration state persisted across restarts."""

    totals: EnergyTotals = field(default_factory=EnergyTotals)
    last_at: float | None = None
    last_solar_w: float | None = None
    last_grid_import_w: float | None = None
    last_grid_export_w: float | None = None
    last_battery_w: float | None = None
    last_home_w: float | None = None
    # Device day counters (``deviceDataEnergy``): the API returns the running
    # totals of one day, so the counter is offset + progress within the day.
    day: str | None = None
    day_last: dict[str, float] = field(default_factory=dict)


@dataclass(slots=True, frozen=True)
class _Readings:
    """One snapshot normalised for the energy integrator."""

    solar_w: float | None
    grid_import_w: float | None
    grid_export_w: float | None
    battery_w: float | None
    home_w: float | None


def _store_key(entry_id: str) -> str:
    return f"{DOMAIN}.{entry_id}.energy"


def _as_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _as_non_negative_float(value: Any) -> float:
    parsed = _as_float(value)
    if parsed is None:
        return 0.0
    return max(parsed, 0.0)


def _positive(value: float) -> float:
    return max(value, 0.0)


def _negative(value: float) -> float:
    return max(-value, 0.0)


class EnergyTracker:
    """Integrate power snapshots into persistent kWh totals."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry_id: str,
        *,
        max_gap_seconds: int = DEFAULT_MAX_GAP_SECONDS,
    ) -> None:
        self._store = Store(
            hass, STORAGE_VERSION, _store_key(entry_id), atomic_writes=True
        )
        self._state = _EnergyState()
        self._max_gap_seconds = max(1, int(max_gap_seconds))
        # True when stored totals of another data source were discarded; the
        # setup uses it to clear the long-term statistics once.
        self.did_reset = False

    @property
    def totals(self) -> EnergyTotals:
        """Return the current cumulative totals."""
        return self._state.totals

    async def async_load(self) -> None:
        """Restore totals and the last integration point from storage."""
        data = await self._store.async_load()
        if not isinstance(data, dict):
            return
        if data.get("data_epoch") != DATA_EPOCH:
            # Totals of another data source: start at zero instead of adding
            # the new, correct values on top of the old, wrong ones.
            _LOGGER.warning(
                "Discarding stored energy totals from an older data source "
                "(epoch %s != %s); the counters start from the device's day value",
                data.get("data_epoch"),
                DATA_EPOCH,
            )
            self.did_reset = True
            return

        totals = data.get("totals")
        if isinstance(totals, dict):
            self._state.totals = EnergyTotals(
                solar_kwh=_as_non_negative_float(totals.get("solar_kwh")),
                grid_import_kwh=_as_non_negative_float(totals.get("grid_import_kwh")),
                grid_export_kwh=_as_non_negative_float(totals.get("grid_export_kwh")),
                battery_charge_kwh=_as_non_negative_float(
                    totals.get("battery_charge_kwh")
                ),
                battery_discharge_kwh=_as_non_negative_float(
                    totals.get("battery_discharge_kwh")
                ),
                home_kwh=_as_non_negative_float(totals.get("home_kwh")),
            )

        last_at = _as_float(data.get("last_at"))
        if last_at is not None and last_at > 0:
            self._state.last_at = last_at
        self._state.last_solar_w = _as_float(data.get("last_solar_w"))
        self._state.last_grid_import_w = _as_float(data.get("last_grid_import_w"))
        self._state.last_grid_export_w = _as_float(data.get("last_grid_export_w"))
        self._state.last_battery_w = _as_float(data.get("last_battery_w"))
        self._state.last_home_w = _as_float(data.get("last_home_w"))
        self._state.day = data.get("day") if isinstance(data.get("day"), str) else None
        for name in ("day_last",):
            stored = data.get(name)
            if isinstance(stored, dict):
                setattr(
                    self._state,
                    name,
                    {
                        str(key): value
                        for key, value in stored.items()
                        if _as_float(value) is not None
                    },
                )
        _LOGGER.debug(
            "Restored energy totals: solar=%.3f kWh, grid in=%.3f kWh, "
            "grid out=%.3f kWh, battery in=%.3f kWh, battery out=%.3f kWh, "
            "home=%.3f kWh",
            self._state.totals.solar_kwh,
            self._state.totals.grid_import_kwh,
            self._state.totals.grid_export_kwh,
            self._state.totals.battery_charge_kwh,
            self._state.totals.battery_discharge_kwh,
            self._state.totals.home_kwh,
        )

    def update_day(self, day: str, values: Mapping[str, float]) -> EnergyTotals:
        """Mirror the device's day totals (customer decision 2026-11-23).

        ``deviceDataEnergy`` returns the running total of one day for one
        device. The counters show exactly that value and therefore drop back to
        ~0 at midnight; Home Assistant treats the drop as a meter reset and
        keeps the long-term sum correct.
        """
        state = self._state
        totals = state.totals
        if not values:
            return totals
        state.day = day
        state.day_last = dict(values)
        for key, value in values.items():
            if hasattr(totals, key):
                setattr(totals, key, max(0.0, value))
        return totals

    def update(
        self,
        snapshot: FelicitySnapshot,
        *,
        now: float | None = None,
    ) -> EnergyTotals:
        """Integrate one snapshot and return the updated totals."""
        timestamp = time() if now is None else float(now)
        readings = self._normalise(snapshot)
        state = self._state

        if state.last_at is None:
            self._set_baseline(readings, timestamp)
            return state.totals

        elapsed = timestamp - state.last_at
        if elapsed <= 0 or elapsed > self._max_gap_seconds:
            _LOGGER.debug(
                "Energy integration gap of %.1f s exceeds %.1f s; "
                "starting a new baseline without extrapolating",
                elapsed,
                self._max_gap_seconds,
            )
            self._set_baseline(readings, timestamp)
            return state.totals

        elapsed_hours = elapsed / 3600.0
        totals = state.totals
        totals.solar_kwh = self._add(
            totals.solar_kwh,
            self._delta(state.last_solar_w, readings.solar_w, elapsed_hours, _positive),
        )
        totals.grid_import_kwh = self._add(
            totals.grid_import_kwh,
            self._delta(
                state.last_grid_import_w,
                readings.grid_import_w,
                elapsed_hours,
                _positive,
            ),
        )
        totals.grid_export_kwh = self._add(
            totals.grid_export_kwh,
            self._delta(
                state.last_grid_export_w,
                readings.grid_export_w,
                elapsed_hours,
                _positive,
            ),
        )
        totals.battery_charge_kwh = self._add(
            totals.battery_charge_kwh,
            self._delta(
                state.last_battery_w,
                readings.battery_w,
                elapsed_hours,
                _positive,
            ),
        )
        totals.battery_discharge_kwh = self._add(
            totals.battery_discharge_kwh,
            self._delta(
                state.last_battery_w,
                readings.battery_w,
                elapsed_hours,
                _negative,
            ),
        )
        totals.home_kwh = self._add(
            totals.home_kwh,
            self._delta(
                state.last_home_w,
                readings.home_w,
                elapsed_hours,
                _positive,
            ),
        )

        self._set_baseline(readings, timestamp)
        return totals

    async def async_save(self) -> None:
        """Persist the current totals and integration point."""
        await self._store.async_save(
            {
                "data_epoch": DATA_EPOCH,
                "totals": {
                    "solar_kwh": self._state.totals.solar_kwh,
                    "grid_import_kwh": self._state.totals.grid_import_kwh,
                    "grid_export_kwh": self._state.totals.grid_export_kwh,
                    "battery_charge_kwh": self._state.totals.battery_charge_kwh,
                    "battery_discharge_kwh": self._state.totals.battery_discharge_kwh,
                    "home_kwh": self._state.totals.home_kwh,
                },
                "last_at": self._state.last_at,
                "last_solar_w": self._state.last_solar_w,
                "last_grid_import_w": self._state.last_grid_import_w,
                "last_grid_export_w": self._state.last_grid_export_w,
                "last_battery_w": self._state.last_battery_w,
                "last_home_w": self._state.last_home_w,
                "day": self._state.day,
                "day_last": self._state.day_last,
            }
        )

    @classmethod
    async def async_remove(cls, hass: HomeAssistant, entry_id: str) -> None:
        """Delete the persisted totals of a removed config entry."""
        store = Store(hass, STORAGE_VERSION, _store_key(entry_id), atomic_writes=True)
        await store.async_remove()

    @staticmethod
    def _normalise(snapshot: FelicitySnapshot) -> _Readings:
        """Build the physical power channels used by the integrator."""
        grid_import = snapshot.grid_import_power_w
        grid_export = snapshot.grid_export_power_w
        if grid_import is None and snapshot.grid_power_w is not None:
            grid_import = max(snapshot.grid_power_w, 0.0)
        if grid_export is None and snapshot.grid_power_w is not None:
            grid_export = max(-snapshot.grid_power_w, 0.0)
        solar = snapshot.solar_power_w
        battery = snapshot.battery_power_w
        # Use the physical channels, never the display-signed grid value: with
        # "positive = export" that value is inverted and would invert the
        # household consumption as well.
        grid = (
            None
            if grid_import is None or grid_export is None
            else grid_import - grid_export
        )
        # PV + discharge + import = consumption + charge + export
        home = (
            solar + grid - battery
            if solar is not None and battery is not None and grid is not None
            else None
        )
        return _Readings(
            solar_w=solar,
            grid_import_w=grid_import,
            grid_export_w=grid_export,
            battery_w=battery,
            home_w=home,
        )

    @staticmethod
    def _delta(
        previous: float | None,
        current: float | None,
        elapsed_hours: float,
        direction: Callable[[float], float],
    ) -> float:
        """Return the energy delta in kWh for one trapezoidal interval."""
        if previous is None or current is None:
            return 0.0
        average_w = (direction(previous) + direction(current)) / 2.0
        return average_w * elapsed_hours / 1000.0

    @staticmethod
    def _add(total: float, delta: float) -> float:
        """Add a delta and round away floating point noise."""
        return round(total + max(delta, 0.0), 6)

    def _set_baseline(self, readings: _Readings, timestamp: float) -> None:
        """Remember the values for the next integration interval."""
        self._state.last_at = timestamp
        self._state.last_solar_w = readings.solar_w
        self._state.last_grid_import_w = readings.grid_import_w
        self._state.last_grid_export_w = readings.grid_export_w
        self._state.last_battery_w = readings.battery_w
        self._state.last_home_w = readings.home_w


__all__ = ["EnergyTotals", "EnergyTracker"]
