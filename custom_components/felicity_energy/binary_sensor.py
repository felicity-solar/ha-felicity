"""Binary sensors for Felicity Energy."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import BINARY_SENSOR_PROBLEM
from .coordinator import FelicityDataUpdateCoordinator
from .entity import device_info_for


def _problem_events(coordinator: FelicityDataUpdateCoordinator) -> list[dict]:
    """Return the open fault events as attribute rows."""
    data = coordinator.data
    if data is None:
        return []
    return [
        {
            "name": warn.name,
            "code": warn.code,
            "type": warn.kind,
            "reported_at": warn.reported_at,
        }
        for warn in data.warnings
        if warn.is_fault
    ]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the problem sensor of every plant subentry."""
    runtime = entry.runtime_data
    for subentry in entry.subentries.values():
        coordinator = runtime.coordinators.get(subentry.subentry_id)
        if coordinator is None:
            continue
        async_add_entities(
            [FelicityProblemSensor(coordinator, entry, subentry)],
            config_subentry_id=subentry.subentry_id,
        )


class FelicityProblemSensor(
    CoordinatorEntity[FelicityDataUpdateCoordinator], BinarySensorEntity
):
    """Report an inverter fault from the deviceDataWarn events.

    The API has no "currently active" flag, so the sensor reports a fault when
    the answer window (default seven days) contains an ``F`` event; the event
    times travel in the ``faults`` attribute. ``is_on`` is ``None`` while the
    endpoint could not be read or answered with an unexpected shape: an account
    without Open API access must not look fault-free.
    """

    _attr_has_entity_name = True
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_translation_key = BINARY_SENSOR_PROBLEM
    _attr_icon = "mdi:alert-circle-outline"

    def __init__(
        self,
        coordinator: FelicityDataUpdateCoordinator,
        entry: ConfigEntry,
        subentry: ConfigSubentry,
    ) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._subentry = subentry
        self._attr_unique_id = f"{subentry.subentry_id}_{BINARY_SENSOR_PROBLEM}"

    @property
    def device_info(self) -> DeviceInfo:
        """Group the sensor under the same device as the numeric entities."""
        return device_info_for(self._entry, self._subentry, self.coordinator.device_sn)

    @property
    def is_on(self) -> bool | None:
        """Return True for an open fault, None when the events are unknown."""
        data = self.coordinator.data
        if data is None or not data.warnings_available:
            return None
        return any(warn.is_fault for warn in data.warnings)

    @property
    def extra_state_attributes(self) -> dict:
        """Expose the open faults without loading the numeric sensors."""
        faults: list[dict] = _problem_events(self.coordinator)
        return {"faults": faults, "fault_count": len(faults)}


__all__ = ["FelicityProblemSensor"]
