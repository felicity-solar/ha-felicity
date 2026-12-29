"""Data-source abstraction shared by cloud, demo and Modbus.

A :class:`FelicityDataProvider` is the narrow interface the coordinator
consumes.  Capabilities are queried per :class:`DeviceRef`, not per provider,
because one Modbus hub may hold writable and read-only devices at once.

``create_provider`` dispatches on ``auth_mode`` **before** any cloud
configuration is built: a Modbus entry never parses a username, token or API
host, so it can never accidentally fall back to the demo client.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .api_cloud import (
    DemoFelicityApiClient,
    FelicityApiClient,
    FelicityClientConfig,
    OAuth2Tokens,
    create_api_client,
)
from .const import (
    AUTH_MODE_DEMO,
    AUTH_MODE_MODBUS,
    CONF_AUTH_MODE,
)
from .device_ref import DeviceRef
from .models import FelicitySnapshot
from .open_api import DeviceEnergy, PlantTotals


@dataclass(slots=True, frozen=True)
class DeviceCapabilities:
    """Per-device capabilities resolved from the data source/profile."""

    needs_time_zone_prime: bool = False
    native_energy: bool | None = (
        None  # None = probe; False = integrate power; True = must succeed
    )
    supports_plant_totals: bool = True
    supports_writes: bool = False


@runtime_checkable
class FelicityDataProvider(Protocol):
    """Narrow read interface consumed by the coordinator."""

    source: str

    def capabilities_for(self, ref: DeviceRef) -> DeviceCapabilities: ...

    async def async_get_snapshot(self, ref: DeviceRef) -> FelicitySnapshot: ...

    async def async_get_plant_totals(self, plant_id: str) -> PlantTotals | None: ...

    async def async_get_device_energy(self, ref: DeviceRef) -> DeviceEnergy | None: ...

    async def async_get_plant_day_energy(
        self, plant_id: str
    ) -> DeviceEnergy | None: ...


class _CloudProviderBase:
    """Common delegation for the two cloud-shaped clients."""

    def __init__(self, client: FelicityApiClient | DemoFelicityApiClient) -> None:
        self._client = client
        self.source = "cloud" if isinstance(client, FelicityApiClient) else "demo"

    @property
    def client(self) -> FelicityApiClient | DemoFelicityApiClient:
        """Expose the wrapped client for the existing cloud entity path."""
        return self._client

    def capabilities_for(self, ref: DeviceRef) -> DeviceCapabilities:
        return DeviceCapabilities(
            needs_time_zone_prime=self.source == "cloud",
            native_energy=None if self.source == "cloud" else False,
            supports_plant_totals=True,
            supports_writes=True,
        )

    async def async_get_snapshot(self, ref: DeviceRef) -> FelicitySnapshot:
        return await self._client.async_get_snapshot(
            device_sn=ref.device_sn, plant_id=ref.plant_id
        )

    async def async_get_plant_totals(self, plant_id: str) -> PlantTotals | None:
        return await self._client.async_get_plant_totals(plant_id)

    async def async_get_device_energy(self, ref: DeviceRef) -> DeviceEnergy | None:
        if self.source == "demo":
            return None
        return await self._client.async_get_device_energy(  # type: ignore[union-attr]
            ref.device_sn or "", plant_id=ref.plant_id
        )

    async def async_get_plant_day_energy(self, plant_id: str) -> DeviceEnergy | None:
        if self.source == "demo":
            return None
        return await self._client.async_get_plant_day_energy(  # type: ignore[union-attr]
            plant_id
        )


class CloudProviderAdapter(_CloudProviderBase):
    """Wraps the real cloud client without changing its signature."""

    source = "cloud"

    def __init__(self, client: FelicityApiClient) -> None:
        super().__init__(client)
        self.source = "cloud"


class DemoProviderAdapter(_CloudProviderBase):
    """Wraps the demo client without changing its signature."""

    source = "demo"

    def __init__(self, client: DemoFelicityApiClient) -> None:
        super().__init__(client)
        self.source = "demo"


TokenUpdateCallback = Callable[[OAuth2Tokens], Awaitable[None] | None] | None


def create_provider(
    hass: HomeAssistant,
    session: aiohttp.ClientSession,
    entry: ConfigEntry,
    *,
    token_update_cb: TokenUpdateCallback = None,
) -> FelicityDataProvider:
    """Build the provider for one config entry.

    The auth mode is read from ``entry.data`` first.  Only login/demo entries
    construct a :class:`FelicityClientConfig`; the Modbus branch builds a
    ``FelicityModbusProvider`` which never touches cloud credentials.
    """
    auth_mode = str(entry.data.get(CONF_AUTH_MODE, "")).strip()
    if auth_mode == AUTH_MODE_MODBUS:
        from .modbus_provider import FelicityModbusProvider

        return FelicityModbusProvider(hass, entry)

    config = FelicityClientConfig.from_mapping(entry.data, entry.options)
    client = create_api_client(session, config, token_update_cb=token_update_cb)
    if auth_mode == AUTH_MODE_DEMO or isinstance(client, DemoFelicityApiClient):
        return DemoProviderAdapter(client)
    return CloudProviderAdapter(client)
