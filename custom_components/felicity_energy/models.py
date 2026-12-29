"""Shared data models and error hierarchy for the Felicity Energy integration.

This module is the single home of :class:`FelicitySnapshot` and the
``FelicityError`` family.  Both cloud and Modbus data sources build the same
immutable snapshot, so the entity layer never needs to know where a value came
from.

``api_cloud.py`` re-exports these names to keep all existing imports working;
new code should import from this module directly.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Final

from .open_api import DeviceWarn

ENERGY_DAY_FIELDS: Final = (
    "solar_energy_kwh",
    "grid_import_energy_kwh",
    "grid_export_energy_kwh",
    "battery_charge_energy_kwh",
    "battery_discharge_energy_kwh",
    "home_energy_kwh",
)
ENERGY_MONTH_FIELDS: Final = tuple(
    field.replace("_energy_kwh", "_energy_month_kwh") for field in ENERGY_DAY_FIELDS
)


class FelicityError(Exception):
    """Base error for the Felicity data sources."""


class FelicityConnectionError(FelicityError):
    """The data source could not be reached or timed out."""


class FelicityAuthError(FelicityError):
    """The access token is missing, invalid or expired."""


class FelicityOpenApiAccessError(FelicityAuthError):
    """The Open API rejected the token for one endpoint.

    Raised by the cloud client on HTTP 401/403 or ``code 998``.  Expired tokens
    are handled by the proactive refresh (a failed refresh raises
    ``FelicityAuthError`` → reauth), so a rejection here means the account is
    not enabled for that endpoint — not that the stored credentials are wrong.
    Callers degrade the affected endpoint instead of starting a reauth loop.
    """


class FelicityApiError(FelicityError):
    """The data source returned an error response."""


class FelicityClientUpgradeRequired(FelicityApiError):
    """The cloud refused this client generation (business code 1006062)."""


class FelicityNoDataError(FelicityError):
    """The source responded, but no usable measurement was present."""


class FelicityOpenApiDisabledError(FelicityNoDataError):
    """The account is not enabled for a mandatory Open API endpoint.

    Raised when ``devicePowerData`` is rejected (HTTP 401/403 or ``code: 998``).
    It stays a :class:`FelicityNoDataError` so the poll degrades to
    ``unavailable`` instead of starting a reauth loop; the config flow can
    still distinguish this permanent case from a device that merely has no
    live reading at the moment.
    """


@dataclass(slots=True, frozen=True)
class FelicitySnapshot:
    """Normalised live values shared by all data sources.

    ``None`` always means "the source did not report this value".  It is never
    replaced with ``0``; Home Assistant renders it as ``unknown`` instead of
    polluting long-term statistics with a made-up zero.
    """

    solar_power_w: float | None = None
    battery_soc: float | None = None
    battery_power_w: float | None = None
    grid_power_w: float | None = None
    home_power_w: float | None = None
    grid_import_power_w: float | None = None
    grid_export_power_w: float | None = None
    # Day counters (running total of the current local day, reset at midnight).
    solar_energy_kwh: float | None = None
    grid_import_energy_kwh: float | None = None
    grid_export_energy_kwh: float | None = None
    battery_charge_energy_kwh: float | None = None
    battery_discharge_energy_kwh: float | None = None
    home_energy_kwh: float | None = None
    # Month counters (running total of the current local month).
    solar_energy_month_kwh: float | None = None
    grid_import_energy_month_kwh: float | None = None
    grid_export_energy_month_kwh: float | None = None
    battery_charge_energy_month_kwh: float | None = None
    battery_discharge_energy_month_kwh: float | None = None
    home_energy_month_kwh: float | None = None
    # Lifetime Home Load counter (0x11AF/0x11B0) used to derive the month
    # total when the native month register is absent or corrupt.
    home_total_energy_kwh: float | None = None
    # Boundaries for ``state_class=total`` + ``last_reset``. None when the
    # values come from the power-integration fallback (cumulative totals).
    energy_reset_day: datetime | None = None
    energy_reset_month: datetime | None = None
    last_reported: datetime | None = None
    work_mode: str | None = None
    device_sn: str | None = None
    source: str = "cloud"

    # Diagnostics of deviceDataBasic / deviceSetting. Missing stays None, never 0.
    collector_sn: str | None = None
    device_status: str | None = None
    device_model: str | None = None
    firmware_version: str | None = None
    rated_power_kwp: float | None = None
    operated_mode: int | None = None
    grid_auto_start_charge_soc: float | None = None
    grid_auto_exit_charge_soc: float | None = None
    gen_auto_start_charge_soc: float | None = None
    gen_auto_exit_charge_soc: float | None = None
    battery_max_charged_current: float | None = None
    battery_max_discharge_current: float | None = None
    open_grid_power_w: float | None = None
    open_battery_soc: float | None = None

    warnings: tuple[DeviceWarn, ...] = ()
    warnings_available: bool = False

    heat_sink_temp_c: float | None = None
    ambient_temp_c: float | None = None

    # Plant totals: the sum over every inverter (separate device/page).
    plant_solar_power_w: float | None = None
    plant_grid_power_w: float | None = None
    plant_battery_power_w: float | None = None
    plant_home_power_w: float | None = None
    plant_battery_soc: float | None = None

    @property
    def latest_fault(self) -> DeviceWarn | None:
        """Return the newest fault event of the current answer window.

        ``deviceDataWarn`` has no "active" flag, so the newest ``F`` event is
        the best available answer. ``None`` when the endpoint was not readable
        or the window carries no fault.
        """
        faults = [warn for warn in self.warnings if warn.is_fault]
        if not faults:
            return None
        return max(
            faults,
            key=lambda warn: warn.reported_at or datetime.min,
        )

    @property
    def has_any_value(self) -> bool:
        """Return True if at least one device-level measurement is present."""
        return any(
            value is not None
            for value in (
                self.solar_power_w,
                self.battery_soc,
                self.battery_power_w,
                self.grid_power_w,
                self.home_power_w,
            )
        )

    @property
    def has_any_plant_value(self) -> bool:
        """Return True if at least one plant-level measurement is present.

        Kept separate from :attr:`has_any_value` so a plant-only snapshot is not
        mistaken for "no data" without widening the cloud no-data check.
        """
        return any(
            value is not None
            for value in (
                self.plant_solar_power_w,
                self.plant_grid_power_w,
                self.plant_battery_power_w,
                self.plant_home_power_w,
                self.plant_battery_soc,
            )
        )
