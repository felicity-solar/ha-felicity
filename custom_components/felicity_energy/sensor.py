"""Sensor platform for Felicity Energy."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfElectricCurrent,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api_cloud import FelicitySnapshot
from .const import (
    BINARY_SENSOR_PROBLEM,
    DAY_ENERGY_SENSORS,
    DOMAIN,
    MONTH_ENERGY_SENSORS,
    SENSOR_ALARM,
    SENSOR_AMBIENT_TEMP,
    SENSOR_BATTERY_CHARGE_ENERGY,
    SENSOR_BATTERY_CHARGE_MONTH_ENERGY,
    SENSOR_BATTERY_DISCHARGE_ENERGY,
    SENSOR_BATTERY_DISCHARGE_MONTH_ENERGY,
    SENSOR_BATTERY_MAX_CHARGED_CURRENT,
    SENSOR_BATTERY_MAX_DISCHARGE_CURRENT,
    SENSOR_BATTERY_POWER,
    SENSOR_BATTERY_SOC,
    SENSOR_COLLECTOR_SN,
    SENSOR_DEVICE_MODEL,
    SENSOR_DEVICE_STATUS,
    SENSOR_FIRMWARE_VERSION,
    SENSOR_GEN_AUTO_EXIT_CHARGE_SOC,
    SENSOR_GEN_AUTO_START_CHARGE_SOC,
    SENSOR_GRID_AUTO_EXIT_CHARGE_SOC,
    SENSOR_GRID_AUTO_START_CHARGE_SOC,
    SENSOR_GRID_EXPORT_ENERGY,
    SENSOR_GRID_EXPORT_MONTH_ENERGY,
    SENSOR_GRID_IMPORT_ENERGY,
    SENSOR_GRID_IMPORT_MONTH_ENERGY,
    SENSOR_GRID_POWER,
    SENSOR_HEAT_SINK_TEMP,
    SENSOR_HOME_ENERGY,
    SENSOR_HOME_MONTH_ENERGY,
    SENSOR_HOME_POWER,
    SENSOR_LAST_FAULT,
    SENSOR_OPERATED_MODE,
    SENSOR_PLANT_BATTERY_POWER,
    SENSOR_PLANT_BATTERY_SOC,
    SENSOR_PLANT_GRID_POWER,
    SENSOR_PLANT_HOME_POWER,
    SENSOR_PLANT_SOLAR_POWER,
    SENSOR_PROBLEM,
    SENSOR_RATED_POWER,
    SENSOR_SOLAR_ENERGY,
    SENSOR_SOLAR_GENERATION_POWER,
    SENSOR_SOLAR_MONTH_ENERGY,
    SENSOR_WORK_MODE,
)
from .coordinator import FelicityDataUpdateCoordinator
from .entity import (
    device_info_for,
    iter_device_targets,
    iter_plant_targets,
    plant_device_info_for,
    sync_device_serial,
)
from .families import resolve_device_family


def _operated_mode_label(data: FelicitySnapshot) -> str | None:
    """Return the family's label of ``operatedMode`` without inventing one.

    Codes outside the confirmed family profile are shown verbatim — the parser
    passes them through unchanged, and an unknown code is still a measured fact
    while a made-up label would not be. An unknown model family has no labels,
    so the raw code stays.
    """
    mode = data.operated_mode
    if mode is None:
        return None
    family = resolve_device_family(data.device_model)
    labels = family.mode_labels if family is not None else {}
    return labels.get(mode, str(mode))


def _fault_text(warn) -> str | None:
    """Return "code · name" for one fault event (either part may be missing)."""
    if warn is None:
        return None
    parts = [part for part in (warn.code, warn.name) if part]
    return " · ".join(parts) or None


def _problem_code(data: FelicitySnapshot) -> str | None:
    """Show only the fault code; the alarm has its own sensor now."""
    if not data.warnings_available:
        return None
    faults = [warn for warn in data.warnings if warn.is_fault]
    if faults:
        return faults[0].code or faults[0].name or "-"
    return "-"


def _alarm_code(data: FelicitySnapshot) -> str | None:
    """Show the alarm code independently of an active fault."""
    if not data.warnings_available:
        return None
    alarms = [warn for warn in data.warnings if not warn.is_fault]
    if alarms:
        return alarms[0].code or alarms[0].name or "-"
    return "-"


@dataclass(frozen=True, kw_only=True)
class FelicitySensorEntityDescription(SensorEntityDescription):
    """Describe a Felicity sensor and how to read it from a snapshot."""

    value_fn: Callable[[FelicitySnapshot], float | str | int | None]
    # Plant totals live on a separate device/page, not on the inverter.
    plant: bool = False


SENSORS: tuple[FelicitySensorEntityDescription, ...] = (
    FelicitySensorEntityDescription(
        key=SENSOR_SOLAR_GENERATION_POWER,
        translation_key=SENSOR_SOLAR_GENERATION_POWER,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0,
        value_fn=lambda data: data.solar_power_w,
    ),
    FelicitySensorEntityDescription(
        key=SENSOR_BATTERY_SOC,
        translation_key=SENSOR_BATTERY_SOC,
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=1,
        value_fn=lambda data: data.battery_soc,
    ),
    FelicitySensorEntityDescription(
        key=SENSOR_BATTERY_POWER,
        translation_key=SENSOR_BATTERY_POWER,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0,
        value_fn=lambda data: data.battery_power_w,
    ),
    FelicitySensorEntityDescription(
        key=SENSOR_GRID_POWER,
        translation_key=SENSOR_GRID_POWER,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0,
        value_fn=lambda data: data.grid_power_w,
    ),
    FelicitySensorEntityDescription(
        key=SENSOR_HOME_POWER,
        translation_key=SENSOR_HOME_POWER,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0,
        icon="mdi:home-lightning-bolt",
        value_fn=lambda data: data.home_power_w,
    ),
    # Day counters reset at local midnight via ``last_reset``; the entity
    # reverts to TOTAL_INCREASING in the power-integration fallback.
    FelicitySensorEntityDescription(
        key=SENSOR_SOLAR_ENERGY,
        translation_key=SENSOR_SOLAR_ENERGY,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=3,
        value_fn=lambda data: data.solar_energy_kwh,
    ),
    FelicitySensorEntityDescription(
        key=SENSOR_GRID_IMPORT_ENERGY,
        translation_key=SENSOR_GRID_IMPORT_ENERGY,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=3,
        value_fn=lambda data: data.grid_import_energy_kwh,
    ),
    FelicitySensorEntityDescription(
        key=SENSOR_GRID_EXPORT_ENERGY,
        translation_key=SENSOR_GRID_EXPORT_ENERGY,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=3,
        value_fn=lambda data: data.grid_export_energy_kwh,
    ),
    FelicitySensorEntityDescription(
        key=SENSOR_BATTERY_CHARGE_ENERGY,
        translation_key=SENSOR_BATTERY_CHARGE_ENERGY,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=3,
        value_fn=lambda data: data.battery_charge_energy_kwh,
    ),
    FelicitySensorEntityDescription(
        key=SENSOR_BATTERY_DISCHARGE_ENERGY,
        translation_key=SENSOR_BATTERY_DISCHARGE_ENERGY,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=3,
        value_fn=lambda data: data.battery_discharge_energy_kwh,
    ),
    FelicitySensorEntityDescription(
        key=SENSOR_HOME_ENERGY,
        translation_key=SENSOR_HOME_ENERGY,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=3,
        value_fn=lambda data: data.home_energy_kwh,
    ),
    # Month counters reset on the first day of the local month.
    FelicitySensorEntityDescription(
        key=SENSOR_SOLAR_MONTH_ENERGY,
        translation_key=SENSOR_SOLAR_MONTH_ENERGY,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=3,
        value_fn=lambda data: data.solar_energy_month_kwh,
    ),
    FelicitySensorEntityDescription(
        key=SENSOR_GRID_IMPORT_MONTH_ENERGY,
        translation_key=SENSOR_GRID_IMPORT_MONTH_ENERGY,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=3,
        value_fn=lambda data: data.grid_import_energy_month_kwh,
    ),
    FelicitySensorEntityDescription(
        key=SENSOR_GRID_EXPORT_MONTH_ENERGY,
        translation_key=SENSOR_GRID_EXPORT_MONTH_ENERGY,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=3,
        value_fn=lambda data: data.grid_export_energy_month_kwh,
    ),
    FelicitySensorEntityDescription(
        key=SENSOR_BATTERY_CHARGE_MONTH_ENERGY,
        translation_key=SENSOR_BATTERY_CHARGE_MONTH_ENERGY,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=3,
        value_fn=lambda data: data.battery_charge_energy_month_kwh,
    ),
    FelicitySensorEntityDescription(
        key=SENSOR_BATTERY_DISCHARGE_MONTH_ENERGY,
        translation_key=SENSOR_BATTERY_DISCHARGE_MONTH_ENERGY,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=3,
        value_fn=lambda data: data.battery_discharge_energy_month_kwh,
    ),
    FelicitySensorEntityDescription(
        key=SENSOR_HOME_MONTH_ENERGY,
        translation_key=SENSOR_HOME_MONTH_ENERGY,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=3,
        value_fn=lambda data: data.home_energy_month_kwh,
    ),
    # Newest fault of ``deviceDataWarn`` as text, so the code and its meaning
    # end up in the recorder history (the problem binary sensor only flips
    # between on/off).
    FelicitySensorEntityDescription(
        key=SENSOR_LAST_FAULT,
        translation_key=SENSOR_LAST_FAULT,
        icon="mdi:alert-circle-outline",
        value_fn=lambda data: _fault_text(data.latest_fault),
    ),
    # -- Open API: deviceDataBasic / deviceSetting (read-only diagnostics) ---
    FelicitySensorEntityDescription(
        key=SENSOR_HEAT_SINK_TEMP,
        translation_key=SENSOR_HEAT_SINK_TEMP,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.heat_sink_temp_c,
    ),
    FelicitySensorEntityDescription(
        key=SENSOR_AMBIENT_TEMP,
        translation_key=SENSOR_AMBIENT_TEMP,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.ambient_temp_c,
    ),
    FelicitySensorEntityDescription(
        key=SENSOR_COLLECTOR_SN,
        translation_key=SENSOR_COLLECTOR_SN,
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:lan-connect",
        value_fn=lambda data: data.collector_sn,
    ),
    FelicitySensorEntityDescription(
        key=SENSOR_DEVICE_STATUS,
        translation_key=SENSOR_DEVICE_STATUS,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.device_status,
    ),
    FelicitySensorEntityDescription(
        key=SENSOR_WORK_MODE,
        translation_key=SENSOR_WORK_MODE,
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:solar-power",
        value_fn=lambda data: data.work_mode,
    ),
    FelicitySensorEntityDescription(
        key=SENSOR_PROBLEM,
        translation_key=SENSOR_PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:alert-circle-outline",
        value_fn=_problem_code,
    ),
    FelicitySensorEntityDescription(
        key=SENSOR_ALARM,
        translation_key=SENSOR_ALARM,
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:alert-outline",
        value_fn=_alarm_code,
    ),
    FelicitySensorEntityDescription(
        key=SENSOR_DEVICE_MODEL,
        translation_key=SENSOR_DEVICE_MODEL,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.device_model,
    ),
    FelicitySensorEntityDescription(
        key=SENSOR_FIRMWARE_VERSION,
        translation_key=SENSOR_FIRMWARE_VERSION,
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:chip",
        value_fn=lambda data: data.firmware_version,
    ),
    FelicitySensorEntityDescription(
        key=SENSOR_RATED_POWER,
        translation_key=SENSOR_RATED_POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="kWp",
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:solar-panel-large",
        value_fn=lambda data: data.rated_power_kwp,
    ),
    FelicitySensorEntityDescription(
        key=SENSOR_OPERATED_MODE,
        translation_key=SENSOR_OPERATED_MODE,
        entity_category=EntityCategory.DIAGNOSTIC,
        device_class=SensorDeviceClass.ENUM,
        value_fn=_operated_mode_label,
    ),
    FelicitySensorEntityDescription(
        key=SENSOR_GRID_AUTO_START_CHARGE_SOC,
        translation_key=SENSOR_GRID_AUTO_START_CHARGE_SOC,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=PERCENTAGE,
        value_fn=lambda data: data.grid_auto_start_charge_soc,
    ),
    FelicitySensorEntityDescription(
        key=SENSOR_GRID_AUTO_EXIT_CHARGE_SOC,
        translation_key=SENSOR_GRID_AUTO_EXIT_CHARGE_SOC,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=PERCENTAGE,
        value_fn=lambda data: data.grid_auto_exit_charge_soc,
    ),
    FelicitySensorEntityDescription(
        key=SENSOR_GEN_AUTO_START_CHARGE_SOC,
        translation_key=SENSOR_GEN_AUTO_START_CHARGE_SOC,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=PERCENTAGE,
        value_fn=lambda data: data.gen_auto_start_charge_soc,
    ),
    FelicitySensorEntityDescription(
        key=SENSOR_GEN_AUTO_EXIT_CHARGE_SOC,
        translation_key=SENSOR_GEN_AUTO_EXIT_CHARGE_SOC,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=PERCENTAGE,
        value_fn=lambda data: data.gen_auto_exit_charge_soc,
    ),
    FelicitySensorEntityDescription(
        key=SENSOR_BATTERY_MAX_CHARGED_CURRENT,
        translation_key=SENSOR_BATTERY_MAX_CHARGED_CURRENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        device_class=SensorDeviceClass.CURRENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        value_fn=lambda data: data.battery_max_charged_current,
    ),
    FelicitySensorEntityDescription(
        key=SENSOR_BATTERY_MAX_DISCHARGE_CURRENT,
        translation_key=SENSOR_BATTERY_MAX_DISCHARGE_CURRENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        device_class=SensorDeviceClass.CURRENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        value_fn=lambda data: data.battery_max_discharge_current,
    ),  # -- Plant totals (sum of every inverter, separate device) ---------------
    FelicitySensorEntityDescription(
        key=SENSOR_PLANT_SOLAR_POWER,
        translation_key=SENSOR_PLANT_SOLAR_POWER,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0,
        plant=True,
        value_fn=lambda data: data.plant_solar_power_w,
    ),
    FelicitySensorEntityDescription(
        key=SENSOR_PLANT_GRID_POWER,
        translation_key=SENSOR_PLANT_GRID_POWER,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0,
        plant=True,
        value_fn=lambda data: data.plant_grid_power_w,
    ),
    FelicitySensorEntityDescription(
        key=SENSOR_PLANT_BATTERY_POWER,
        translation_key=SENSOR_PLANT_BATTERY_POWER,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0,
        plant=True,
        value_fn=lambda data: data.plant_battery_power_w,
    ),
    FelicitySensorEntityDescription(
        key=SENSOR_PLANT_HOME_POWER,
        translation_key=SENSOR_PLANT_HOME_POWER,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0,
        plant=True,
        value_fn=lambda data: data.plant_home_power_w,
    ),
    FelicitySensorEntityDescription(
        key=SENSOR_PLANT_BATTERY_SOC,
        translation_key=SENSOR_PLANT_BATTERY_SOC,
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=1,
        plant=True,
        value_fn=lambda data: data.plant_battery_soc,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up device sensors and plant total sensors from their own coordinators."""
    # Migration: the problem entity used to be a binary_sensor. Remove the old
    # registry row so the text sensor can take over the same visible name.
    registry = er.async_get(hass)
    for subentry in entry.subentries.values():
        old_entity_id = registry.async_get_entity_id(
            "binary_sensor",
            DOMAIN,
            f"{subentry.subentry_id}_{BINARY_SENSOR_PROBLEM}",
        )
        if old_entity_id is not None:
            registry.async_remove(old_entity_id)
    for subentry, coordinator in iter_device_targets(entry):
        async_add_entities(
            (
                FelicitySensor(coordinator, entry, subentry, description)
                for description in SENSORS
                if not description.plant
            ),
            config_subentry_id=subentry.subentry_id,
        )
    for subentry, coordinator in iter_plant_targets(entry):
        async_add_entities(
            (
                FelicitySensor(coordinator, entry, subentry, description)
                for description in SENSORS
                if description.plant
            ),
            config_subentry_id=subentry.subentry_id,
        )


class FelicitySensor(CoordinatorEntity[FelicityDataUpdateCoordinator], SensorEntity):
    """A single live value read from Felicity Cloud."""

    entity_description: FelicitySensorEntityDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: FelicityDataUpdateCoordinator,
        entry: ConfigEntry,
        subentry: ConfigSubentry,
        description: FelicitySensorEntityDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._entry = entry
        self._subentry = subentry
        self._attr_unique_id = f"{subentry.subentry_id}_{description.key}"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        sync_device_serial(self.hass, self._entry, self._subentry, self.coordinator)

    @property
    def native_value(self) -> float | str | int | None:
        """Return the normalised value, or None for a missing metric."""
        if self.coordinator.data is None:
            return None
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def state_class(self) -> SensorStateClass | str | None:
        """Use ``total`` for day/month counters, ``total_increasing`` on fallback."""
        key = self.entity_description.key
        if key in DAY_ENERGY_SENSORS or key in MONTH_ENERGY_SENSORS:
            data = self.coordinator.data
            if data is not None and data.energy_reset_day is not None:
                return SensorStateClass.TOTAL
            return SensorStateClass.TOTAL_INCREASING
        return self.entity_description.state_class

    @property
    def last_reset(self) -> datetime | None:
        """Return the local day or month boundary for the counter."""
        data = self.coordinator.data
        if data is None:
            return None
        key = self.entity_description.key
        if key in DAY_ENERGY_SENSORS:
            return data.energy_reset_day
        if key in MONTH_ENERGY_SENSORS:
            return data.energy_reset_month
        return None

    @property
    def options(self) -> list[str] | None:
        """Keep the enum state inside the offered options.

        Home Assistant rejects an enum sensor whose state is not listed in
        ``options``. The family profile names the meaning of each code; a code
        outside it (or an unknown model family) is appended on the fly, so a
        factual unknown code never breaks the entity and is never mislabelled.
        """
        if self.entity_description.key == SENSOR_OPERATED_MODE:
            data = self.coordinator.data
            family = resolve_device_family(
                data.device_model if data is not None else None
            )
            options = list(family.mode_labels.values()) if family else []
            value = self.native_value
            if isinstance(value, str) and value not in options:
                options.append(value)
            return options
        options = self.entity_description.options
        if options is None:
            return None
        value = self.native_value
        if isinstance(value, str) and value not in options:
            return [*options, value]
        return options

    @property
    def icon(self) -> str | None:
        """Use directional icons for the signed power sensors."""
        key = self.entity_description.key
        value = self.native_value
        if key == SENSOR_BATTERY_POWER:
            if value is None:
                return "mdi:battery-unknown"
            if value > 0:
                return "mdi:battery-arrow-up"
            if value < 0:
                return "mdi:battery-arrow-down"
            return "mdi:battery"
        if key == SENSOR_GRID_POWER:
            if value is None:
                return "mdi:transmission-tower-off"
            if value > 0:
                return "mdi:transmission-tower-import"
            if value < 0:
                return "mdi:transmission-tower-export"
            return "mdi:transmission-tower"
        return self.entity_description.icon

    @property
    def extra_state_attributes(self) -> dict[str, datetime | str | float | None]:
        """Expose provenance without overloading the numeric state."""
        data = self.coordinator.data
        if data is None:
            return {}
        attributes: dict[str, datetime | str | float | None] = {
            "last_reported": data.last_reported,
            "work_mode": data.work_mode,
            "device_sn": data.device_sn,
            "source": data.source,
        }
        # ``battery_soc`` is ``devicePowerData.emsSoc`` as reported (a 0 is a
        # real 0 %), the raw value rides along as ``open_battery_soc``.
        # ``open_grid_power_w`` mirrors the resolved grid value before the
        # display-sign option is applied.
        if self.entity_description.key == SENSOR_GRID_POWER:
            attributes["open_grid_power_w"] = data.open_grid_power_w
        elif self.entity_description.key == SENSOR_BATTERY_SOC:
            attributes["open_battery_soc"] = data.open_battery_soc
        elif self.entity_description.key == SENSOR_LAST_FAULT:
            fault = data.latest_fault
            attributes.update(
                {
                    "fault_code": fault.code if fault else None,
                    "fault_name": fault.name if fault else None,
                    "fault_type": fault.kind if fault else None,
                    "fault_time": fault.reported_at if fault else None,
                    "fault_count": len(
                        [warn for warn in data.warnings if warn.is_fault]
                    ),
                }
            )
        return attributes

    @property
    def device_info(self) -> DeviceInfo:
        """Group all entities under the physical inverter or the plant."""
        if self.entity_description.plant:
            return plant_device_info_for(self._entry, self._subentry)
        return device_info_for(self._entry, self._subentry, self.coordinator)
