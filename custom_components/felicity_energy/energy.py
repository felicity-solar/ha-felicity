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
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, tzinfo
from time import time
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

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
# 7 = 0.20.0 switches day counters from total_increasing to total + last_reset
#     and adds native month counters from the IVGM8K register map.
# 8 = 0.20.0 clears the statistics written during the short power-integration
#     period and stores baselines for cumulative and month accumulation.
# Older totals from another source must not be continued.
DATA_EPOCH = 8
DEFAULT_MAX_GAP_SECONDS = 300

_MONTH_FIELDS: tuple[str, ...] = (
    "solar_month_kwh",
    "grid_import_month_kwh",
    "grid_export_month_kwh",
    "battery_charge_month_kwh",
    "battery_discharge_month_kwh",
    "home_month_kwh",
)


def energy_reset_times(tz: tzinfo | None = None) -> tuple[datetime, datetime]:
    """Return the local day and month boundaries used for ``last_reset``.

    Both returned datetimes are UTC-aware so Home Assistant can compare them
    with state timestamps regardless of the configured time zone.
    """
    zone = tz if isinstance(tz, tzinfo) else None
    zone = zone or dt_util.DEFAULT_TIME_ZONE or UTC
    now = datetime.now(zone)
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    month_start = day_start.replace(day=1)
    return day_start.astimezone(UTC), month_start.astimezone(UTC)


@dataclass(slots=True)
class EnergyTotals:
    """Day and month energy counters in kWh."""

    solar_kwh: float = 0.0
    grid_import_kwh: float = 0.0
    grid_export_kwh: float = 0.0
    battery_charge_kwh: float = 0.0
    battery_discharge_kwh: float = 0.0
    home_kwh: float = 0.0
    solar_month_kwh: float = 0.0
    grid_import_month_kwh: float = 0.0
    grid_export_month_kwh: float = 0.0
    battery_charge_month_kwh: float = 0.0
    battery_discharge_month_kwh: float = 0.0
    home_month_kwh: float = 0.0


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
    month: str | None = None
    # Per-day measured values of the current month, used to accumulate the
    # month counter when the source only reports day totals.
    month_days: dict[str, dict[str, float]] = field(default_factory=dict)
    # Lifetime counters (older Modbus firmware): baselines for the derived
    # day/month deltas, persisted across restarts.
    cum_day: str | None = None
    cum_month: str | None = None
    cum_day_start: dict[str, float] = field(default_factory=dict)
    cum_month_start: dict[str, float] = field(default_factory=dict)
    cum_last: dict[str, float] = field(default_factory=dict)
    # Lifetime Home Load counter baseline for deriving the month value when
    # the native HomeLoad month register is absent or corrupt.
    home_lifetime_month: str | None = None
    home_lifetime_start: float | None = None
    home_last_lifetime: float | None = None


@dataclass(slots=True, frozen=True)
class _Readings:
    """One snapshot normalised for the energy integrator."""

    solar_w: float | None
    grid_import_w: float | None
    grid_export_w: float | None
    battery_w: float | None
    home_w: float | None


def _store_key(entry_id: str, device_key: str | None = None) -> str:
    # Modbus holds several inverters in one entry.  Without device_key their
    # cumulative counters would overwrite each other in the same store.
    suffix = f".{device_key}" if device_key else ""
    return f"{DOMAIN}.{entry_id}{suffix}.energy"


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
        device_key: str | None = None,
        max_gap_seconds: int = DEFAULT_MAX_GAP_SECONDS,
    ) -> None:
        self._store = Store(
            hass,
            STORAGE_VERSION,
            _store_key(entry_id, device_key),
            atomic_writes=True,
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
                **{
                    key: _as_non_negative_float(totals.get(key))
                    for key in (
                        "solar_kwh",
                        "grid_import_kwh",
                        "grid_export_kwh",
                        "battery_charge_kwh",
                        "battery_discharge_kwh",
                        "home_kwh",
                        *_MONTH_FIELDS,
                    )
                }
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
        self._state.month = (
            data.get("month") if isinstance(data.get("month"), str) else None
        )
        self._state.cum_day = (
            data.get("cum_day") if isinstance(data.get("cum_day"), str) else None
        )
        self._state.cum_month = (
            data.get("cum_month") if isinstance(data.get("cum_month"), str) else None
        )
        self._state.home_lifetime_month = (
            data.get("home_lifetime_month")
            if isinstance(data.get("home_lifetime_month"), str)
            else None
        )
        self._state.home_lifetime_start = _as_float(data.get("home_lifetime_start"))
        self._state.home_last_lifetime = _as_float(data.get("home_last_lifetime"))
        for name in (
            "day_last",
            "cum_day_start",
            "cum_month_start",
            "cum_last",
        ):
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
        stored_days = data.get("month_days")
        if isinstance(stored_days, dict):
            self._state.month_days = {
                str(day): {
                    str(key): float(value)
                    for key, value in day_values.items()
                    if _as_float(value) is not None
                }
                for day, day_values in stored_days.items()
                if isinstance(day_values, dict)
            }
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

    def update_day(
        self,
        day: str,
        values: Mapping[str, float],
        *,
        month_values: Mapping[str, float] | None = None,
        home_total: float | None = None,
    ) -> EnergyTotals:
        """Mirror the device's day and month running totals.

        Both counters reset at a known boundary (local midnight / first of the
        month) and are exposed with ``state_class=total`` + ``last_reset``, so
        Home Assistant does not have to guess a reset from the drop size.
        Without native month values the month counter is derived from the
        lifetime Home Load counter (when available) or summed from the
        measured day totals of the current month.
        """
        state = self._state
        totals = state.totals
        if not values and not month_values:
            return totals
        native = dict(month_values or {})
        if home_total is not None and "home_month_kwh" not in native:
            month = day[:7] if len(day) >= 7 else day
            if state.home_lifetime_month != month:
                state.home_lifetime_start = (
                    state.home_last_lifetime
                    if state.home_lifetime_month is not None
                    and state.home_last_lifetime is not None
                    else home_total
                )
                state.home_lifetime_month = month
            state.home_last_lifetime = home_total
            derived = max(0.0, home_total - (state.home_lifetime_start or 0.0))
            native["home_month_kwh"] = derived
        if values:
            state.day = day
            state.day_last = dict(values)
            for key, value in values.items():
                if hasattr(totals, key):
                    setattr(totals, key, max(0.0, value))
        for key, value in native.items():
            if hasattr(totals, key):
                setattr(totals, key, max(0.0, value))
        if values:
            self._accumulate_month(day, values, native=native)
        return totals

    def update_cumulative(self, day: str, values: Mapping[str, float]) -> EnergyTotals:
        """Derive day and month deltas from lifetime counters.

        Older IVGM8K firmware rejects the day/month registers but serves the
        lifetime counters.  The baseline of each day/month is the last known
        lifetime value before the boundary, persisted in storage so a restart
        does not lose the current period's progress.
        """
        state = self._state
        totals = state.totals
        if not values:
            return totals
        month = day[:7] if len(day) >= 7 else day
        if state.cum_day != day:
            state.cum_day_start = {
                key: state.cum_last.get(key, value) for key, value in values.items()
            }
            state.cum_day = day
        if state.cum_month != month:
            state.cum_month_start = {
                key: state.cum_last.get(key, value) for key, value in values.items()
            }
            state.cum_month = month
        for key, raw in values.items():
            current = float(raw)
            day_start = state.cum_day_start.get(key)
            if day_start is None or current < day_start:
                day_start = current
                state.cum_day_start[key] = current
            month_start = state.cum_month_start.get(key)
            if month_start is None or current < month_start:
                month_start = current
                state.cum_month_start[key] = current
            if hasattr(totals, key):
                setattr(totals, key, max(0.0, current - day_start))
            month_key = key.replace("_kwh", "_month_kwh")
            if hasattr(totals, month_key):
                setattr(totals, month_key, max(0.0, current - month_start))
            state.cum_last[key] = current
        return totals

    @property
    def has_month_values(self) -> bool:
        """True when the current month has at least one measured day value."""
        return any(bool(values) for values in self._state.month_days.values())

    def _accumulate_month(
        self,
        day: str,
        values: Mapping[str, float],
        *,
        native: Mapping[str, float] | None = None,
    ) -> None:
        """Sum measured day totals of the current month per channel.

        Channels with a native month counter (``native`` keys) keep the
        device's value; the remaining channels are summed from the measured
        day totals, so one missing month register does not blank the channel.
        """
        state = self._state
        month = day[:7] if len(day) >= 7 else day
        if state.month != month:
            state.month = month
            state.month_days = {}
        state.month_days[day] = {
            key: max(0.0, float(value)) for key, value in values.items()
        }
        totals = state.totals
        for key in (
            "solar_kwh",
            "grid_import_kwh",
            "grid_export_kwh",
            "battery_charge_kwh",
            "battery_discharge_kwh",
            "home_kwh",
        ):
            month_key = key.replace("_kwh", "_month_kwh")
            if native and month_key in native:
                continue
            parts = [
                day_values[key]
                for day_values in state.month_days.values()
                if key in day_values
            ]
            if not parts:
                continue
            if hasattr(totals, month_key):
                setattr(totals, month_key, math.fsum(parts))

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
                    **{key: getattr(self._state.totals, key) for key in _MONTH_FIELDS},
                },
                "last_at": self._state.last_at,
                "last_solar_w": self._state.last_solar_w,
                "last_grid_import_w": self._state.last_grid_import_w,
                "last_grid_export_w": self._state.last_grid_export_w,
                "last_battery_w": self._state.last_battery_w,
                "last_home_w": self._state.last_home_w,
                "day": self._state.day,
                "day_last": self._state.day_last,
                "month": self._state.month,
                "month_days": self._state.month_days,
                "cum_day": self._state.cum_day,
                "cum_month": self._state.cum_month,
                "cum_day_start": self._state.cum_day_start,
                "cum_month_start": self._state.cum_month_start,
                "cum_last": self._state.cum_last,
                "home_lifetime_month": self._state.home_lifetime_month,
                "home_lifetime_start": self._state.home_lifetime_start,
                "home_last_lifetime": self._state.home_last_lifetime,
            }
        )

    @classmethod
    async def async_remove(
        cls, hass: HomeAssistant, entry_id: str, *, device_key: str | None = None
    ) -> None:
        """Delete the persisted totals of an entry or one Modbus device."""
        store = Store(
            hass,
            STORAGE_VERSION,
            _store_key(entry_id, device_key),
            atomic_writes=True,
        )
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
