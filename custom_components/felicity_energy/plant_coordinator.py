"""Plant-level aggregation for Modbus inverters.

A plant coordinator never opens a Modbus connection.  It only reads the latest
snapshots of its device coordinators, so a slow or failed inverter cannot make
the plant issue duplicate requests.  Partial failures become ``unknown``
fields; a plant with no usable source at all becomes ``unavailable``.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
)

from .const import (
    CONF_MODBUS_GRID_SOURCE,
    CONF_MODBUS_HOME_SOURCE,
    CONF_MODBUS_SOC_SOURCE,
    NAME,
)
from .coordinator import FelicityDataUpdateCoordinator
from .models import FelicitySnapshot

_LOGGER = logging.getLogger(__name__)


class FelicityPlantCoordinator(DataUpdateCoordinator[FelicitySnapshot]):
    """Aggregate one plant from its device coordinators."""

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        subentry: ConfigSubentry,
        device_coordinators: Mapping[str, FelicityDataUpdateCoordinator],
        update_interval: timedelta,
        *,
        source: str = "modbus",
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
        self.config_entry = entry
        self.subentry = subentry
        self.plant_id = str(subentry.data.get("plant_id") or "")
        self.source = source
        self.device_coordinators = dict(device_coordinators)
        self.grid_source_device = subentry.data.get(CONF_MODBUS_GRID_SOURCE)
        self.home_source_device = subentry.data.get(CONF_MODBUS_HOME_SOURCE)
        self.soc_source_device = subentry.data.get(CONF_MODBUS_SOC_SOURCE)

    @staticmethod
    def _usable(coordinator: FelicityDataUpdateCoordinator) -> bool:
        return bool(coordinator.last_update_success and coordinator.data is not None)

    def _sum(self, field: str) -> float | None:
        values: list[float] = []
        for coordinator in self.device_coordinators.values():
            if not self._usable(coordinator):
                return None
            value = getattr(coordinator.data, field)
            if value is None:
                return None
            values.append(float(value))
        return sum(values) if values else None

    def _from_source(self, source_key: object, field: str) -> float | None:
        if not isinstance(source_key, str) or not source_key:
            # Local TCP plants created by the dialog have no source selection.
            # With a single inverter there is no ambiguity: use its readings.
            if len(self.device_coordinators) != 1:
                return None
            coordinator = next(iter(self.device_coordinators.values()))
            if coordinator.plant_id != self.plant_id or not self._usable(coordinator):
                return None
            value = getattr(coordinator.data, field)
            return None if value is None else float(value)
        coordinator = self.device_coordinators.get(source_key)
        if (
            coordinator is None
            or coordinator.plant_id != self.plant_id
            or not self._usable(coordinator)
        ):
            return None
        value = getattr(coordinator.data, field)
        return None if value is None else float(value)

    async def _async_update_data(self) -> FelicitySnapshot:
        """Aggregate the latest device snapshots without extra Modbus reads."""
        devices = list(self.device_coordinators.values())
        if not any(self._usable(device) for device in devices):
            raise UpdateFailed(f"No usable Modbus device for plant {self.plant_id!r}")
        snapshot = FelicitySnapshot(
            source=self.source,
            plant_solar_power_w=self._sum("solar_power_w"),
            plant_battery_power_w=self._sum("battery_power_w"),
            plant_grid_power_w=self._from_source(
                self.grid_source_device, "grid_power_w"
            ),
            plant_home_power_w=self._from_source(
                self.home_source_device, "home_power_w"
            ),
            plant_battery_soc=self._from_source(self.soc_source_device, "battery_soc"),
        )
        if not snapshot.has_any_plant_value:
            raise UpdateFailed(f"Plant {self.plant_id!r} has no usable aggregate value")
        return snapshot
