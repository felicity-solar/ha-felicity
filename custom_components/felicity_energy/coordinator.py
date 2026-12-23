"""Data update coordinator for Felicity Energy."""

from __future__ import annotations

import logging
import time
from dataclasses import replace
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
)

from .api_cloud import (
    DemoFelicityApiClient,
    FelicityApiClient,
    FelicityApiError,
    FelicityAuthError,
    FelicityConnectionError,
    FelicityError,
    FelicityNoDataError,
    FelicitySnapshot,
)
from .const import NAME, PLANT_TOTALS_INTERVAL
from .energy import EnergyTotals, EnergyTracker
from .open_api import PlantTotals

_LOGGER = logging.getLogger(__name__)

FelicityClient = FelicityApiClient | DemoFelicityApiClient


class FelicityDataUpdateCoordinator(DataUpdateCoordinator[FelicitySnapshot]):
    """Poll the Felicity Cloud once per configured interval."""

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        subentry: ConfigSubentry,
        client: FelicityClient,
        update_interval: timedelta,
        energy_tracker: EnergyTracker,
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
        self.client = client
        self.config_entry = entry
        self.subentry = subentry
        self.plant_id = str(subentry.data.get("plant_id") or "")
        self.device_sn = subentry.data.get("device_sn")
        self.energy_tracker = energy_tracker
        # ``None`` = not probed yet. Accounts without Open API access fall back
        # to integrating the live power instead of the device day counters.
        self._energy_api: bool | None = (
            None if isinstance(client, FelicityApiClient) else False
        )
        # Plant totals are refreshed less often than the device snapshot.
        self._plant_totals: PlantTotals | None = None
        self._plant_totals_at = 0.0

    async def _async_with_plant_totals(
        self, snapshot: FelicitySnapshot
    ) -> FelicitySnapshot:
        """Attach the summed plant values (refreshed every few minutes).

        The device entities keep the inverter values; the plant page reads the
        ``plant_*`` fields. A failed summary never fails the poll.
        """
        now = time.monotonic()
        if (
            self._plant_totals is None
            or now - self._plant_totals_at >= PLANT_TOTALS_INTERVAL
        ):
            try:
                totals = await self.client.async_get_plant_totals(self.plant_id)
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
        """Prefer the device's day counters, fall back to the power integration.

        Customer mapping of 2026-11-20: the six counters come from
        ``deviceDataEnergy`` (today's running totals). The power integration
        stays as the fallback for accounts without Open API access.
        """
        if self._energy_api is False:
            return self.energy_tracker.update(snapshot)
        try:
            # Plant-wide counters first: the plant page must show the energy of
            # all inverters, not only of the master device (customer report
            # 2026-12-14: 12-inverter plant, 87.5 kWh vs 46.1 kWh today).
            energy = await self.client.async_get_plant_day_energy(  # type: ignore[union-attr]
                self.plant_id
            )
            if energy is None or not energy.values:
                energy = await self.client.async_get_device_energy(  # type: ignore[union-attr]
                    self.device_sn or "", plant_id=self.plant_id
                )
        except FelicityError as err:
            if self._energy_api is None:
                # First attempt failed: no usable energy endpoint for this
                # account, so integrate the live power like before.
                self._energy_api = False
                _LOGGER.debug(
                    "Device energy endpoint unavailable, integrating power: %s", err
                )
                return self.energy_tracker.update(snapshot)
            # It worked before: hold the counters instead of inventing energy.
            _LOGGER.debug("Energy day counters unavailable for this poll: %s", err)
            return self.energy_tracker.totals
        if energy is None or not energy.day or not energy.values:
            if self._energy_api is None:
                self._energy_api = False
                return self.energy_tracker.update(snapshot)
            return self.energy_tracker.totals
        self._energy_api = True
        return self.energy_tracker.update_day(energy.day, energy.values)

    async def _async_update_data(self) -> FelicitySnapshot:
        """Fetch one snapshot and update the cumulative energy totals.

        Any failure marks all entities unavailable.  There is intentionally no
        stale-data fallback and no zero filling: both would corrupt long-term
        energy statistics.
        """
        try:
            # Customer decision 2026-11-20: the live values belong to the
            # selected inverter, not to the plant aggregate. ``plantPowerData``
            # reported 32.6 kW while the device itself measured 1.2 kW.
            snapshot = await self.client.async_get_snapshot(
                device_sn=self.device_sn, plant_id=self.plant_id
            )
        except FelicityAuthError as err:
            raise ConfigEntryAuthFailed("Felicity Cloud authentication failed") from err
        except (FelicityConnectionError, FelicityApiError, FelicityNoDataError) as err:
            raise UpdateFailed(str(err)) from err
        except TimeoutError as err:
            raise UpdateFailed("Timeout while polling Felicity Cloud") from err
        except Exception as err:
            _LOGGER.exception("Unexpected error while polling Felicity Cloud")
            raise UpdateFailed(f"Unexpected Felicity Cloud error: {err}") from err

        snapshot = await self._async_with_plant_totals(snapshot)
        totals = await self._async_update_energy(snapshot)
        try:
            await self.energy_tracker.async_save()
        except Exception:
            _LOGGER.warning(
                "Could not persist Felicity energy totals; continuing in memory",
                exc_info=True,
            )

        return replace(
            snapshot,
            solar_energy_kwh=totals.solar_kwh,
            grid_import_energy_kwh=totals.grid_import_kwh,
            grid_export_energy_kwh=totals.grid_export_kwh,
            battery_charge_energy_kwh=totals.battery_charge_kwh,
            battery_discharge_energy_kwh=totals.battery_discharge_kwh,
            home_energy_kwh=totals.home_kwh,
        )
