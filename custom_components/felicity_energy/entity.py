"""Shared entity helpers for Felicity Energy."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.event import async_call_later

from .const import DOMAIN, WRITE_READ_BACK_SECONDS
from .coordinator import FelicityDataUpdateCoordinator


def device_info_for(
    entry: ConfigEntry, subentry: ConfigSubentry, serial: str | None
) -> DeviceInfo:
    """Group the entities of one plant subentry under one device."""
    plant_id = str(subentry.data.get("plant_id") or subentry.subentry_id)
    return DeviceInfo(
        identifiers={(DOMAIN, f"{entry.entry_id}:{plant_id}")},
        name=subentry.title or entry.title,
        manufacturer="Felicity Solar",
        model=subentry.data.get("device_model") or "Hybrid inverter (Felicity Cloud)",
        serial_number=serial,
        configuration_url="https://github.com/felicity-solar/ha-felicity",
    )


def plant_device_info_for(entry: ConfigEntry, subentry: ConfigSubentry) -> DeviceInfo:
    """Group the summed plant values on their own device.

    The device page of the selected inverter must not show plant totals
    (customer, 2026-11-20); the summary lives on ``<plant> (plant)``.
    """
    plant_id = str(subentry.data.get("plant_id") or subentry.subentry_id)
    return DeviceInfo(
        identifiers={(DOMAIN, f"{entry.entry_id}:{plant_id}:plant")},
        name=f"{subentry.title or entry.title} (plant)",
        manufacturer="Felicity Solar",
        model="Plant (sum of inverters)",
        via_device=(DOMAIN, f"{entry.entry_id}:{plant_id}"),
        configuration_url="https://github.com/felicity-solar/ha-felicity",
    )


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
    coordinator: FelicityDataUpdateCoordinator,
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
