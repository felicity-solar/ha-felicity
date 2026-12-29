"""Shared entity helpers for Felicity Energy."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import (
    CONF_MODBUS_HOST,
    CONF_MODBUS_HUB_NAME,
    CONF_MODBUS_PORT,
    CONF_PLANT_ID,
    DOMAIN,
    SUBENTRY_MODBUS_DEVICE,
    SUBENTRY_PLANT,
    WRITE_READ_BACK_SECONDS,
)
from .coordinator import FelicityDataUpdateCoordinator
from .models import FelicitySnapshot

type AnyCoordinator = DataUpdateCoordinator[FelicitySnapshot]


def _hub_identifier(entry: ConfigEntry, subentry: ConfigSubentry | None = None) -> str:
    hub = ""
    if subentry is not None:
        hub = str(subentry.data.get(CONF_MODBUS_HUB_NAME) or "")
    hub = hub or str(entry.data.get(CONF_MODBUS_HUB_NAME) or "")
    return f"{entry.entry_id}:hub:{hub or 'default'}"


def _configuration_url() -> str:
    return "https://github.com/felicity-solar/ha-felicity"


def hub_device_info(entry: ConfigEntry) -> DeviceInfo:
    """Device Registry row for the Home Assistant Modbus hub of this entry.

    The inverters and the plant devices link to it with ``via_device``, so the
    hub itself must exist in the registry.
    """
    hub = str(entry.data.get(CONF_MODBUS_HUB_NAME) or "default")
    return DeviceInfo(
        identifiers={(DOMAIN, _hub_identifier(entry))},
        name=f"Modbus hub {hub}",
        manufacturer="Home Assistant",
        model="Modbus hub (configuration.yaml)",
        configuration_url=_configuration_url(),
    )


def device_info_for(
    entry: ConfigEntry,
    subentry: ConfigSubentry,
    coordinator: AnyCoordinator,
) -> DeviceInfo:
    """Group the device-level entities of one subentry under one device.

    A Modbus device subentry gets its own device with the device subentry id as
    the stable identifier and links to the hub device. The real serial comes
    from the register snapshot; a synthetic internal id is never exposed as a
    Device Registry serial number. Cloud keeps the legacy plant grouping.
    """
    if subentry.subentry_type == SUBENTRY_MODBUS_DEVICE:
        data = getattr(coordinator, "data", None)
        serial = data.device_sn if data is not None else None
        model = (data.device_model if data is not None else None) or subentry.data.get(
            "device_model"
        )
        hub = str(
            subentry.data.get(CONF_MODBUS_HUB_NAME)
            or entry.data.get(CONF_MODBUS_HUB_NAME)
            or ""
        ).strip()
        host = str(subentry.data.get(CONF_MODBUS_HOST) or "").strip()
        port = subentry.data.get(CONF_MODBUS_PORT)
        if not hub and host and port is not None:
            # Local TCP device: the endpoint is its connection identity.
            model = f"{model} ({host}:{port})" if model else f"{host}:{port}"
        info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry.entry_id}:{subentry.subentry_id}")},
            name=subentry.title or entry.title,
            manufacturer="Felicity Solar",
            model=model,
            serial_number=serial if serial else None,
            configuration_url=_configuration_url(),
        )
        if hub:
            # Legacy YAML-hub entry: the inverter belongs to the HA hub device.
            info["via_device"] = (DOMAIN, _hub_identifier(entry, subentry))
        return info
    serial = getattr(coordinator, "device_sn", None)
    plant_id = str(subentry.data.get(CONF_PLANT_ID) or subentry.subentry_id)
    return DeviceInfo(
        identifiers={(DOMAIN, f"{entry.entry_id}:{plant_id}")},
        name=subentry.title or entry.title,
        manufacturer="Felicity Solar",
        model=subentry.data.get("device_model") or "Hybrid inverter (Felicity Cloud)",
        serial_number=serial,
        configuration_url=_configuration_url(),
    )


def plant_device_info_for(entry: ConfigEntry, subentry: ConfigSubentry) -> DeviceInfo:
    """Group the summed plant values on their own device.

    The device page of a selected inverter must not show plant totals
    (customer, 2026-11-20); the summary lives on ``<plant> (plant)``. For a
    Modbus plant the parent is the hub device, not one of the inverters.
    """
    plant_id = str(subentry.data.get(CONF_PLANT_ID) or subentry.subentry_id)
    modbus = getattr(entry.runtime_data, "is_modbus", False)
    identifiers = {
        (
            DOMAIN,
            (
                f"{entry.entry_id}:{subentry.subentry_id}:plant"
                if modbus
                else f"{entry.entry_id}:{plant_id}:plant"
            ),
        )
    }
    via_device: tuple[str, str] | None = None
    if not modbus:
        via_device = (DOMAIN, f"{entry.entry_id}:{plant_id}")
    elif str(entry.data.get(CONF_MODBUS_HUB_NAME) or "").strip():
        via_device = (DOMAIN, _hub_identifier(entry))
    info = DeviceInfo(
        identifiers=identifiers,
        name=f"{subentry.title or entry.title} (plant)",
        manufacturer="Felicity Solar",
        model="Plant (sum of inverters)",
        configuration_url=_configuration_url(),
    )
    if via_device is not None:
        info["via_device"] = via_device
    return info


@callback
def sync_device_serial(
    hass: HomeAssistant,
    entry: ConfigEntry,
    subentry: ConfigSubentry,
    coordinator: FelicityDataUpdateCoordinator,
) -> None:
    """Correct a stale Device Registry serial from an older register decode.

    Home Assistant applies ``serial_number`` from ``device_info`` when a device
    is created, but does not refresh it on later entity registrations. A
    corrected profile would therefore leave the old, unreadable serial in an
    existing installation unless it is updated explicitly.
    """
    data = getattr(coordinator, "data", None)
    serial = data.device_sn if data is not None else None
    if not serial:
        return
    registry = dr.async_get(hass)
    identifiers = device_info_for(entry, subentry, coordinator).get("identifiers")
    device = registry.async_get_device(identifiers=identifiers)
    if device is not None and device.serial_number != serial:
        registry.async_update_device(device.id, serial_number=serial)


def iter_device_targets(
    entry: ConfigEntry,
) -> Iterator[tuple[ConfigSubentry, AnyCoordinator]]:
    """Yield every subentry that owns device-level entities.

    Cloud/demo: the plant subentry (the single coordinator carries both device
    and plant values). Modbus: each device subentry with its own coordinator.
    """
    runtime = entry.runtime_data
    for subentry in entry.subentries.values():
        if subentry.subentry_type == SUBENTRY_MODBUS_DEVICE:
            coordinator = runtime.device_coordinators.get(subentry.subentry_id)
        elif subentry.subentry_type == SUBENTRY_PLANT and not runtime.is_modbus:
            coordinator = runtime.coordinators.get(subentry.subentry_id)
        else:
            continue
        if coordinator is not None:
            yield subentry, coordinator


def iter_plant_targets(
    entry: ConfigEntry,
) -> Iterator[tuple[ConfigSubentry, AnyCoordinator]]:
    """Yield every plant subentry with the coordinator holding its totals."""
    runtime = entry.runtime_data
    for subentry in entry.subentries.values():
        if subentry.subentry_type != SUBENTRY_PLANT:
            continue
        coordinator = runtime.plant_coordinators.get(
            subentry.subentry_id
        ) or runtime.coordinators.get(subentry.subentry_id)
        if coordinator is not None:
            yield subentry, coordinator


def ref_for_coordinator(coordinator: AnyCoordinator) -> Any | None:
    """Return the DeviceRef of a device coordinator, or None for cloud/plant."""
    if isinstance(coordinator, FelicityDataUpdateCoordinator):
        return coordinator.ref
    return None


def remove_control_entities(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Drop the opt-in control entities from the registry.

    Without this, disabling ``enable_controls`` leaves the entities restored
    as ``unavailable`` rows, which looks like a broken integration instead of
    a feature that is switched off.
    """
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if entity.domain in ("select", "number") and entity.unique_id:
            registry.async_remove(entity.entity_id)


def schedule_read_back(
    hass: HomeAssistant,
    coordinator: AnyCoordinator,
    delay: float = WRITE_READ_BACK_SECONDS,
) -> None:
    """Refresh once after a write: the API returns no result.

    The entity never sets an assumed value. Thirty seconds after the POST the
    coordinator reads the device again, so an unchanged value is visible as
    exactly that — the write did not arrive.
    """

    @callback
    def _refresh(_now: object) -> None:
        hass.async_create_task(coordinator.async_request_refresh())

    async_call_later(hass, delay, _refresh)
