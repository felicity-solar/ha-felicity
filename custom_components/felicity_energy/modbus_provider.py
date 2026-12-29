"""Home Assistant-facing provider for Modbus inverters.

The provider owns hub resolution, profile lookup, error translation and the
final snapshot mapping.  The device model stays free of Home Assistant imports;
this module is the only place that reads entry options or applies the user's
grid sign convention.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util
from modbus_connection.exceptions import (
    ModbusConnectionError,
    ModbusExceptionError,
    ModbusProtocolError,
    ModbusTimeoutError,
)

from .api_cloud import _apply_grid_sign
from .const import (
    CONF_GRID_POWER_SIGN,
    CONF_MODBUS_DEFAULT_PROFILE,
    CONF_MODBUS_HUB_NAME,
    GRID_POWER_SIGNS,
    GRID_SIGN_POSITIVE_IMPORT,
)
from .device_ref import DeviceRef
from .modbus_device import FelicityModbusDevice
from .modbus_link import acquire_unit
from .modbus_profiles import (
    ModbusProfile,
    get_profile,
)
from .modbus_tcp_link import TcpUnitPool
from .models import (
    FelicityApiError,
    FelicityConnectionError,
    FelicityError,
    FelicityNoDataError,
    FelicitySnapshot,
)
from .open_api import DeviceEnergy, PlantTotals
from .provider import DeviceCapabilities

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant


class FelicityModbusProvider:
    """Read Modbus devices through the common :class:`FelicityDataProvider` API."""

    source = "modbus"

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        *,
        allow_simulated_profiles: bool = False,
        tcp_pool: TcpUnitPool | None = None,
    ) -> None:
        self.hass = hass
        self.entry = entry
        self.hub_name = str(entry.data.get(CONF_MODBUS_HUB_NAME) or "").strip()
        self.default_profile = entry.data.get(CONF_MODBUS_DEFAULT_PROFILE)
        self.allow_simulated_profiles = allow_simulated_profiles
        self._tcp = tcp_pool if tcp_pool is not None else TcpUnitPool()
        self._devices: dict[str, FelicityModbusDevice] = {}
        # Energy derived from the current poll's snapshot, consumed once so the
        # coordinator does not trigger a second full register read per cycle.
        self._pending_energy: dict[str, DeviceEnergy | None] = {}

    def _profile_for(self, ref: DeviceRef) -> ModbusProfile:
        # The hub name is only meaningful for legacy YAML-hub entries; local TCP
        # devices carry their own endpoint instead.
        if self.hub_name and ref.hub_name and ref.hub_name != self.hub_name:
            raise FelicityApiError(
                f"Modbus device {ref.device_key!r} belongs to hub "
                f"{ref.hub_name!r}, entry holds {self.hub_name!r}"
            )
        class_kwargs: dict[str, int] = {}
        if ref.device_type is not None:
            class_kwargs["device_type"] = ref.device_type
        if ref.device_sub_type is not None:
            class_kwargs["device_sub_type"] = ref.device_sub_type
        return get_profile(
            ref.profile or self.default_profile,
            allow_simulated=self.allow_simulated_profiles,
            **class_kwargs,
        )

    def capabilities_for(self, ref: DeviceRef) -> DeviceCapabilities:
        """Capabilities are profile-specific, not hub-wide."""
        profile = self._profile_for(ref)
        return DeviceCapabilities(
            needs_time_zone_prime=False,
            native_energy=profile.native_energy,
            supports_plant_totals=True,
            supports_writes=profile.supports_writes,
        )

    def _grid_sign(self) -> str:
        merged: dict[str, Any] = {**self.entry.data, **self.entry.options}
        sign = str(merged.get(CONF_GRID_POWER_SIGN, GRID_SIGN_POSITIVE_IMPORT))
        return sign if sign in GRID_POWER_SIGNS else GRID_SIGN_POSITIVE_IMPORT

    def clear_devices(self) -> None:
        """Drop cached devices after a hub reload or a subentry removal."""
        self._devices.clear()
        self._pending_energy.clear()

    def endpoint_for(self, ref: DeviceRef) -> str:
        """Human-readable address used in translated error messages."""
        if ref.host and ref.port is not None:
            return f"{ref.host}:{ref.port}/{ref.unit_id}"
        return f"{self.hub_name}/{ref.unit_id}"

    async def async_get_device(self, ref: DeviceRef) -> FelicityModbusDevice:
        """Return a device bound to its live unit.

        Local devices come from this integration's own connection pool; legacy
        hub entries resolve the HA hub on every call so ``modbus.reload`` cannot
        leave a device attached to a closed hub.  Caching only avoids work while
        the same unit object is still live.
        """
        if ref.host and ref.port is not None:
            if ref.unit_id is None:
                raise FelicityApiError(
                    f"Modbus device {ref.device_key!r} has no unit id"
                )
            unit = await self._tcp.async_get_unit(
                ref.host, int(ref.port), int(ref.unit_id)
            )
        else:
            unit = acquire_unit(self.hass, ref)
        cached = self._devices.get(ref.device_key)
        if cached is not None and cached.modbus_unit is unit:
            return cached
        profile = self._profile_for(ref)
        device = FelicityModbusDevice(unit, profile=profile)
        self._devices[ref.device_key] = device
        return device

    async def async_close(self) -> None:
        """Close the local TCP connections owned by this provider."""
        await self._tcp.async_close()

    @staticmethod
    def _translate(error: Exception, *, address: str) -> FelicityError:
        """Map third-party Modbus errors without inventing a structured code."""
        if isinstance(error, FelicityError):
            return error
        if isinstance(
            error,
            (ModbusConnectionError, ModbusTimeoutError, ModbusProtocolError, OSError),
        ):
            return FelicityConnectionError(
                f"Modbus connection failed at {address}: {type(error).__name__}"
            )
        if isinstance(error, (ModbusExceptionError, ValueError, AttributeError)):
            return FelicityApiError(
                f"Modbus request rejected at {address}: {type(error).__name__}"
            )
        return FelicityApiError(
            f"Modbus request failed at {address}: {type(error).__name__}"
        )

    async def _async_update_device(self, ref: DeviceRef) -> FelicityModbusDevice:
        device = await self.async_get_device(ref)
        try:
            await device.async_update()
        except Exception as err:  # third-party errors need translation here
            raise self._translate(err, address=self.endpoint_for(ref)) from err
        return device

    def _energy_from_device(
        self, device: FelicityModbusDevice, ref: DeviceRef
    ) -> DeviceEnergy | None:
        """Derive native day/month counters from an already-read device."""
        profile = self._profile_for(ref)
        if not profile.native_energy:
            return None
        day = datetime.now(dt_util.DEFAULT_TIME_ZONE).date().isoformat()
        if not device.native_day_energy:
            legacy = device.legacy_energy()
            if not legacy:
                return None
            return DeviceEnergy(day=day, cumulative=True, **legacy)
        snapshot = device.to_snapshot()
        return DeviceEnergy(
            day=day,
            solar_kwh=snapshot.solar_energy_kwh,
            grid_import_kwh=snapshot.grid_import_energy_kwh,
            grid_export_kwh=snapshot.grid_export_energy_kwh,
            battery_charge_kwh=snapshot.battery_charge_energy_kwh,
            battery_discharge_kwh=snapshot.battery_discharge_energy_kwh,
            home_kwh=snapshot.home_energy_kwh,
            solar_month_kwh=snapshot.solar_energy_month_kwh,
            grid_import_month_kwh=snapshot.grid_import_energy_month_kwh,
            grid_export_month_kwh=snapshot.grid_export_energy_month_kwh,
            battery_charge_month_kwh=snapshot.battery_charge_energy_month_kwh,
            battery_discharge_month_kwh=snapshot.battery_discharge_energy_month_kwh,
            home_month_kwh=snapshot.home_energy_month_kwh,
        )

    async def async_get_snapshot(self, ref: DeviceRef) -> FelicitySnapshot:
        """Read one inverter and return the shared snapshot type."""
        device = await self._async_update_device(ref)
        snapshot = device.to_snapshot()
        if not snapshot.has_any_value:
            raise FelicityNoDataError(
                f"Modbus device {ref.device_key!r} reported no usable measurement"
            )
        # The coordinator asks for device energy right after this call; keep the
        # counters from this exact read so it does not re-read all registers.
        self._pending_energy[ref.device_key] = self._energy_from_device(device, ref)
        raw_grid = snapshot.grid_power_w
        return replace(
            snapshot,
            source=self.source,
            grid_power_w=_apply_grid_sign(raw_grid, self._grid_sign()),
            open_grid_power_w=raw_grid,
            open_battery_soc=snapshot.battery_soc,
        )

    async def async_get_plant_totals(self, plant_id: str) -> PlantTotals | None:
        """Modbus plant values are aggregated locally by the plant coordinator."""
        return None

    async def async_get_plant_day_energy(self, plant_id: str) -> DeviceEnergy | None:
        """Local Modbus has no plant-wide day-counter endpoint."""
        return None

    async def async_get_device_energy(self, ref: DeviceRef) -> DeviceEnergy | None:
        """Return native day and month counters of a verified profile."""
        if not self._profile_for(ref).native_energy:
            return None
        if ref.device_key in self._pending_energy:
            return self._pending_energy.pop(ref.device_key)
        device = await self._async_update_device(ref)
        return self._energy_from_device(device, ref)
