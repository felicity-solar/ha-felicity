"""Data update coordinators for cloud and Modbus devices."""

from __future__ import annotations

import logging
import time
from dataclasses import replace
from datetime import timedelta, tzinfo
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
)

from .api_cloud import FelicityApiClient
from .const import NAME, PLANT_TOTALS_INTERVAL
from .device_ref import DeviceRef
from .energy import EnergyTotals, EnergyTracker, energy_reset_times
from .models import (
    FelicityApiError,
    FelicityAuthError,
    FelicityConnectionError,
    FelicityError,
    FelicityNoDataError,
    FelicitySnapshot,
)
from .open_api import DeviceEnergy, PlantTotals
from .provider import DeviceCapabilities, FelicityDataProvider

_LOGGER = logging.getLogger(__name__)


class FelicityDataUpdateCoordinator(DataUpdateCoordinator[FelicitySnapshot]):
    """Poll one inverter through the source-agnostic provider."""

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        subentry: ConfigSubentry,
        provider: FelicityDataProvider | Any,
        update_interval: timedelta,
        energy_tracker: EnergyTracker,
        *,
        ref: DeviceRef | None = None,
    ) -> None:
        plant_name = str(subentry.title or subentry.data.get("plant_id") or "")
        super().__init__(
            hass,
            _LOGGER,
            name=f"{NAME} ({plant_name})",
            update_interval=update_interval,
            always_update=False,
            config_entry=entry,
        )
        # A raw cloud client keeps the historical call signature.  New setups
        # pass a provider plus a DeviceRef; no platform needs to know which.
        self._uses_provider = isinstance(getattr(type(provider), "source", None), str)
        self.provider: FelicityDataProvider | None = (
            provider if self._uses_provider else None
        )
        self.client = None if self._uses_provider else provider
        self.config_entry = entry
        self.subentry = subentry
        self.plant_id = str(subentry.data.get("plant_id") or "")
        self.device_sn = subentry.data.get("device_sn")
        self.energy_tracker = energy_tracker
        self.ref = ref or DeviceRef(
            plant_id=self.plant_id,
            device_key=str(subentry.subentry_id),
            hub_name=None,
            unit_id=None,
            profile=None,
            device_sn=self.device_sn,
        )
        if self.provider is not None:
            self.capabilities: DeviceCapabilities = self.provider.capabilities_for(
                self.ref
            )
            self.source = self.provider.source
        else:
            self.capabilities = DeviceCapabilities(
                needs_time_zone_prime=True,
                # The legacy demo client has no native day-counter endpoints.
                native_energy=(
                    None if hasattr(provider, "async_get_plant_day_energy") else False
                ),
                supports_plant_totals=True,
                supports_writes=True,
            )
            self.source = "cloud"
        self._energy_api: bool | None = (
            None
            if self.capabilities.native_energy is None
            else self.capabilities.native_energy
        )
        # True only once a native day-counter reading has actually arrived.
        # A profile that declares native energy but whose device refuses the
        # registers must not show power-integration or zero substitutes.
        self._has_native_energy = False
        self._has_native_month = False
        self._plant_totals: PlantTotals | None = None
        self._plant_totals_at = 0.0

    # -- provider delegation -------------------------------------------------
    async def _async_get_snapshot(self) -> FelicitySnapshot:
        if self.provider is not None:
            return await self.provider.async_get_snapshot(self.ref)
        return await self.client.async_get_snapshot(  # type: ignore[union-attr]
            device_sn=self.device_sn, plant_id=self.plant_id
        )

    async def _async_get_plant_totals(self) -> PlantTotals | None:
        if self.provider is not None:
            return await self.provider.async_get_plant_totals(self.plant_id)
        return await self.client.async_get_plant_totals(self.plant_id)  # type: ignore[union-attr]

    async def _async_get_device_energy(self) -> DeviceEnergy | None:
        if self.provider is not None:
            return await self.provider.async_get_device_energy(self.ref)
        return await self.client.async_get_device_energy(  # type: ignore[union-attr]
            self.device_sn or "", plant_id=self.plant_id
        )

    async def _async_get_plant_day_energy(self) -> DeviceEnergy | None:
        if self.provider is not None:
            return await self.provider.async_get_plant_day_energy(self.plant_id)
        return await self.client.async_get_plant_day_energy(  # type: ignore[union-attr]
            self.plant_id
        )

    async def _async_with_plant_totals(
        self, snapshot: FelicitySnapshot
    ) -> FelicitySnapshot:
        """Attach the summed plant values; a failed summary never fails the poll."""
        now = time.monotonic()
        if (
            not self.capabilities.supports_plant_totals
            or self._plant_totals is None
            or now - self._plant_totals_at >= PLANT_TOTALS_INTERVAL
        ):
            try:
                totals = await self._async_get_plant_totals()
            except (FelicityError, TimeoutError) as err:
                _LOGGER.debug("Plant totals unavailable: %s", err)
                totals = None
            if totals is not None:
                self._plant_totals = totals
                self._plant_totals_at = now
        totals = self._plant_totals
        if totals is None:
            return snapshot
        return replace(
            snapshot,
            plant_solar_power_w=totals.solar_power_w,
            plant_grid_power_w=totals.grid_power_w,
            plant_battery_power_w=totals.battery_power_w,
            plant_home_power_w=totals.home_power_w,
            plant_battery_soc=(
                totals.battery_soc
                if totals.battery_soc is not None
                else snapshot.battery_soc
            ),
        )

    async def _async_update_energy(self, snapshot: FelicitySnapshot) -> EnergyTotals:
        """Prefer verified day counters; integrate power when absent."""
        if self._energy_api is False:
            self._has_native_energy = False
            self._has_native_month = False
            return self.energy_tracker.update(snapshot)
        try:
            # Plant-wide counters first: the plant page must show the energy of
            # all inverters, not only of the master device (customer report
            # 2026-12-14: 12-inverter plant, 87.5 kWh vs 46.1 kWh today).
            energy = await self._async_get_plant_day_energy()
            if energy is None or not energy.values:
                energy = await self._async_get_device_energy()
        except FelicityError as err:
            if self._energy_api is None:
                self._energy_api = False
                _LOGGER.debug(
                    "Device energy endpoint unavailable, integrating power: %s", err
                )
                return self.energy_tracker.update(snapshot)
            # A required native source failed: hold the counters, never invent.
            _LOGGER.debug("Energy day counters unavailable for this poll: %s", err)
            return self.energy_tracker.totals
        if energy is None or not energy.day or not energy.values:
            if self._energy_api is None:
                self._energy_api = False
                return self.energy_tracker.update(snapshot)
            return self.energy_tracker.totals
        self._energy_api = True
        self._has_native_energy = True
        if energy.cumulative:
            # Lifetime counters: the tracker derives the day/month deltas from
            # persisted baselines and always produces both periods.
            self._has_native_month = True
            return self.energy_tracker.update_cumulative(energy.day, energy.values)
        totals = self.energy_tracker.update_day(
            energy.day,
            energy.values,
            month_values=energy.month_values,
            home_total=snapshot.home_total_energy_kwh,
        )
        if (
            energy.month_values
            or snapshot.home_total_energy_kwh is not None
            or self.energy_tracker.has_month_values
        ):
            self._has_native_month = True
        return totals

    async def _async_update_data(self) -> FelicitySnapshot:
        """Fetch one snapshot and update cumulative energy without stale fallback."""
        try:
            snapshot = await self._async_get_snapshot()
        except FelicityAuthError as err:
            raise ConfigEntryAuthFailed("Felicity authentication failed") from err
        except (FelicityConnectionError, FelicityApiError, FelicityNoDataError) as err:
            raise UpdateFailed(str(err)) from err
        except TimeoutError as err:
            raise UpdateFailed(f"Timeout while polling {self.source}") from err
        except Exception as err:
            _LOGGER.exception("Unexpected error while polling %s", self.source)
            raise UpdateFailed(f"Unexpected {self.source} error: {err}") from err

        snapshot = await self._async_with_plant_totals(snapshot)
        totals = await self._async_update_energy(snapshot)
        try:
            await self.energy_tracker.async_save()
        except Exception:
            _LOGGER.warning(
                "Could not persist Felicity energy totals; continuing in memory",
                exc_info=True,
            )

        # Only show values that actually came from day/month registers, or
        # from power integration when the source has no native counters at
        # all.  Never substitute integration or 0 for a refused register.
        show_day = self._has_native_energy or self._energy_api is False
        show_month = self._has_native_month
        reset_day, reset_month = (
            energy_reset_times(self._energy_time_zone())
            if self._has_native_energy
            else (None, None)
        )
        return replace(
            snapshot,
            solar_energy_kwh=totals.solar_kwh if show_day else None,
            grid_import_energy_kwh=totals.grid_import_kwh if show_day else None,
            grid_export_energy_kwh=totals.grid_export_kwh if show_day else None,
            battery_charge_energy_kwh=(totals.battery_charge_kwh if show_day else None),
            battery_discharge_energy_kwh=(
                totals.battery_discharge_kwh if show_day else None
            ),
            home_energy_kwh=totals.home_kwh if show_day else None,
            solar_energy_month_kwh=(totals.solar_month_kwh if show_month else None),
            grid_import_energy_month_kwh=(
                totals.grid_import_month_kwh if show_month else None
            ),
            grid_export_energy_month_kwh=(
                totals.grid_export_month_kwh if show_month else None
            ),
            battery_charge_energy_month_kwh=(
                totals.battery_charge_month_kwh if show_month else None
            ),
            battery_discharge_energy_month_kwh=(
                totals.battery_discharge_month_kwh if show_month else None
            ),
            home_energy_month_kwh=(totals.home_month_kwh if show_month else None),
            energy_reset_day=reset_day,
            energy_reset_month=reset_month if show_month else None,
        )

    def _energy_time_zone(self) -> Any:
        """Return the plant or device time zone that defines the day boundary."""
        client = (
            getattr(self.provider, "client", None) if self.provider else self.client
        )
        if isinstance(client, FelicityApiClient):
            candidate = client.plant_time_zone(self.plant_id)
            if isinstance(candidate, tzinfo):
                return candidate
        return None
