"""Writable settings of a Felicity device (opt-in control path).

These entities only exist when ``enable_controls`` is on. Every write passes
the rules in :mod:`custom_components.felicity_energy.controls`; the state
always comes from the coordinator, never from an assumed value.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfElectricCurrent
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api_cloud import FelicityError, FelicitySnapshot
from .const import (
    CONF_ENABLE_CONTROLS,
    NUMBER_BATTERY_MAX_CHARGED_CURRENT,
    NUMBER_BATTERY_MAX_DISCHARGE_CURRENT,
    NUMBER_GEN_AUTO_EXIT_CHARGE_SOC,
    NUMBER_GEN_AUTO_START_CHARGE_SOC,
    NUMBER_GRID_AUTO_EXIT_CHARGE_SOC,
    NUMBER_GRID_AUTO_START_CHARGE_SOC,
)
from .controls import SETTING_FIELDS, FelicityWriteError
from .coordinator import FelicityDataUpdateCoordinator
from .entity import (
    device_info_for,
    iter_device_targets,
    ref_for_coordinator,
    remove_control_entities,
    schedule_read_back,
)
from .open_api import SettingParams

_UNITS: dict[str, str] = {
    NUMBER_GRID_AUTO_START_CHARGE_SOC: PERCENTAGE,
    NUMBER_GRID_AUTO_EXIT_CHARGE_SOC: PERCENTAGE,
    NUMBER_GEN_AUTO_START_CHARGE_SOC: PERCENTAGE,
    NUMBER_GEN_AUTO_EXIT_CHARGE_SOC: PERCENTAGE,
    NUMBER_BATTERY_MAX_CHARGED_CURRENT: UnitOfElectricCurrent.AMPERE,
    NUMBER_BATTERY_MAX_DISCHARGE_CURRENT: UnitOfElectricCurrent.AMPERE,
}

_DEVICE_CLASSES: dict[str, NumberDeviceClass | None] = {
    NUMBER_GRID_AUTO_START_CHARGE_SOC: None,
    NUMBER_GRID_AUTO_EXIT_CHARGE_SOC: None,
    NUMBER_GEN_AUTO_START_CHARGE_SOC: None,
    NUMBER_GEN_AUTO_EXIT_CHARGE_SOC: None,
    NUMBER_BATTERY_MAX_CHARGED_CURRENT: NumberDeviceClass.CURRENT,
    NUMBER_BATTERY_MAX_DISCHARGE_CURRENT: NumberDeviceClass.CURRENT,
}

_ICONS: dict[str, str] = {
    NUMBER_GRID_AUTO_START_CHARGE_SOC: "mdi:battery-charging-20",
    NUMBER_GRID_AUTO_EXIT_CHARGE_SOC: "mdi:battery-charging-80",
    NUMBER_GEN_AUTO_START_CHARGE_SOC: "mdi:engine",
    NUMBER_GEN_AUTO_EXIT_CHARGE_SOC: "mdi:engine-off",
    NUMBER_BATTERY_MAX_CHARGED_CURRENT: "mdi:current-dc",
    NUMBER_BATTERY_MAX_DISCHARGE_CURRENT: "mdi:current-dc",
}


@dataclass(frozen=True, kw_only=True)
class FelicityNumberEntityDescription(NumberEntityDescription):
    """A writable number plus the read-side accessor."""

    value_fn: Callable[[FelicitySnapshot], float | None] = lambda data: None


def _read(key: str) -> Callable[[FelicitySnapshot], float | None]:
    return lambda data: getattr(data, key, None)


def _descriptions(
    settings: SettingParams,
) -> tuple[FelicityNumberEntityDescription, ...]:
    """Build the entities with the model's ranges where the API reports them."""
    descriptions: list[FelicityNumberEntityDescription] = []
    for key, field in SETTING_FIELDS.items():
        reported = settings.ranges.get(field.api_field)
        descriptions.append(
            FelicityNumberEntityDescription(
                key=key,
                translation_key=key,
                native_min_value=(
                    reported.min_value if reported is not None else field.min_value
                ),
                native_max_value=(
                    reported.max_value if reported is not None else field.max_value
                ),
                native_step=field.step,
                native_unit_of_measurement=_UNITS.get(key, field.unit),
                device_class=_DEVICE_CLASSES.get(key),
                mode=NumberMode.BOX,
                icon=_ICONS.get(key),
                entity_category=EntityCategory.CONFIG,
                value_fn=_read(key),
            )
        )
    return tuple(descriptions)


async def _async_settings(
    entry: ConfigEntry, coordinator: FelicityDataUpdateCoordinator
) -> SettingParams:
    """Read the model-dependent ranges once, best effort.

    Modbus ranges come from the verified profile; cloud uses the device params
    endpoint. The documented ranges stay the fallback when neither answers.
    """
    ref = ref_for_coordinator(coordinator)
    if ref is not None and ref.is_modbus:
        return entry.runtime_data.writes.settings_for_ref(ref)
    data = coordinator.data
    device_sn = (data.device_sn if data is not None else None) or (
        coordinator.device_sn
    )
    if not device_sn:
        return SettingParams()
    try:
        return await entry.runtime_data.writes.async_get_settings(
            coordinator.plant_id, device_sn
        )
    except FelicityError:
        return SettingParams()


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Add the setting entities when the user enabled controls."""
    if not entry.options.get(CONF_ENABLE_CONTROLS, True):
        remove_control_entities(hass, entry)
        return
    runtime = entry.runtime_data
    for subentry, coordinator in iter_device_targets(entry):
        ref = ref_for_coordinator(coordinator)
        # Modbus profiles decide per device whether writing is allowed at all.
        if (
            ref is not None
            and ref.is_modbus
            and not runtime.writes.supports_writes_for(ref)
        ):
            continue
        async_add_entities(
            (
                FelicitySettingNumber(coordinator, entry, subentry, description)
                for description in _descriptions(
                    await _async_settings(entry, coordinator)
                )
            ),
            config_subentry_id=subentry.subentry_id,
        )


class FelicitySettingNumber(
    CoordinatorEntity[FelicityDataUpdateCoordinator], NumberEntity
):
    """One writable numeric device setting."""

    entity_description: FelicityNumberEntityDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: FelicityDataUpdateCoordinator,
        entry: ConfigEntry,
        subentry: ConfigSubentry,
        description: FelicityNumberEntityDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._entry = entry
        self._subentry = subentry
        self._attr_unique_id = f"{subentry.subentry_id}_number_{description.key}"

    @property
    def native_value(self) -> float | None:
        """Return the value the device reported last, or None."""
        if self.coordinator.data is None:
            return None
        return self.entity_description.value_fn(self.coordinator.data)

    async def async_set_native_value(self, value: float) -> None:
        """Validate locally, write, then let the coordinator read back."""
        writes = self._entry.runtime_data.writes
        ref = ref_for_coordinator(self.coordinator)
        try:
            if ref is not None and ref.is_modbus:
                await writes.async_write_number_for(
                    self.entity_description.key, value, ref=ref
                )
            else:
                data = self.coordinator.data
                device_sn = (data.device_sn if data is not None else None) or (
                    self.coordinator.device_sn
                )
                if not device_sn:
                    raise HomeAssistantError("The device serial is not known yet")
                await writes.async_write_number(
                    self.entity_description.key,
                    value,
                    plant_id=self.coordinator.plant_id,
                    device_sn=device_sn,
                )
        except FelicityWriteError as err:
            raise HomeAssistantError(str(err)) from err
        except FelicityError as err:
            raise HomeAssistantError(f"The device rejected the write: {err}") from err
        schedule_read_back(self.hass, self.coordinator)

    @property
    def device_info(self) -> DeviceInfo:
        """Group the setting under the device it belongs to."""
        return device_info_for(self._entry, self._subentry, self.coordinator)
