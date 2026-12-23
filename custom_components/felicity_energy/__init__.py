"""The Felicity Energy integration."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any, Final

import voluptuous as vol
from homeassistant.components import frontend
from homeassistant.components.http import StaticPathConfig
from homeassistant.components.recorder import get_instance as _recorder_instance
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api_cloud import (
    DemoFelicityApiClient,
    FelicityApiClient,
    FelicityClientConfig,
    FelicityError,
    OAuth2Tokens,
    create_api_client,
)
from .const import (
    CONF_ACCESS_TOKEN,
    CONF_REFRESH_TOKEN,
    CONF_SCAN_INTERVAL,
    CONF_TOKEN_EXPIRES_AT,
    CONFIG_FLOW_VERSION,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    ISSUE_UNKNOWN_DEVICE_FAMILY,
    LEGACY_TEMPERATURE_SENSORS,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
    PLATFORMS,
    SENSOR_BATTERY_CHARGE_ENERGY,
    SENSOR_BATTERY_DISCHARGE_ENERGY,
    SENSOR_GRID_EXPORT_ENERGY,
    SENSOR_GRID_IMPORT_ENERGY,
    SENSOR_HOME_ENERGY,
    SENSOR_SOLAR_ENERGY,
    SUBENTRY_PLANT,
    VERSION,
)
from .controls import DeviceWriteController, FelicityWriteError
from .coordinator import FelicityDataUpdateCoordinator
from .dashboard import (
    async_create_dashboard,
    async_remove_dashboard,
    async_watch_entity_changes,
)
from .energy import EnergyTracker
from .entity import schedule_read_back

_LOGGER = logging.getLogger(__name__)

SERVICE_SET_SETTINGS: Final = "set_settings"
CARD_URL: Final = f"/{DOMAIN}/felicity-controls-card.js"

type FelicityClient = FelicityApiClient | DemoFelicityApiClient


@dataclass
class FelicityRuntimeData:
    """Objects shared by all platforms of one config entry."""

    client: FelicityClient
    # One coordinator per plant subentry (key: subentry_id).
    coordinators: dict[str, FelicityDataUpdateCoordinator]
    # Shared write rules (role guard, 2 writes/min/device) for all entities.
    writes: DeviceWriteController
    listener_registered: bool = False
    skip_next_reload: bool = False


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Replace the mislabelled temperature sensors when moving to version 5.

    The 0.13.x draft exposed four temperature entities: ``inverter_temp_max``,
    ``inverter_temp_min``, ``battery_temp_max`` and ``battery_temp_min``. The
    T-REX does not deliver the ``devTemp*`` fields at all, and ``tempMax`` /
    ``tempMin`` are the inverter's heat sink and ambient readings (customer
    confirmation 2026-11-19). They are removed here; the corrected
    ``heat_sink_temp`` / ``ambient_temp`` entities are created by the sensor
    platform during the same setup.
    """
    if entry.version >= CONFIG_FLOW_VERSION:
        return True
    if entry.version < 5:
        registry = er.async_get(hass)
        for subentry in entry.subentries.values():
            for key in LEGACY_TEMPERATURE_SENSORS:
                entity_id = registry.async_get_entity_id(
                    "sensor", DOMAIN, f"{subentry.subentry_id}_{key}"
                )
                if entity_id is not None:
                    registry.async_remove(entity_id)
    hass.config_entries.async_update_entry(entry, version=CONFIG_FLOW_VERSION)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Felicity Energy from a config entry."""
    await _async_register_frontend(hass)
    _async_register_services(hass)
    config = FelicityClientConfig.from_mapping(entry.data, entry.options)
    session = async_get_clientsession(hass)

    def _persist_refreshed_tokens(tokens: OAuth2Tokens) -> None:
        """Persist rotated OAuth2 tokens without triggering a reload loop."""
        runtime: FelicityRuntimeData | None = entry.runtime_data
        if runtime is None:
            return
        data = {
            **entry.data,
            CONF_ACCESS_TOKEN: tokens.access_token,
            CONF_TOKEN_EXPIRES_AT: tokens.expires_at,
        }
        if tokens.refresh_token:
            data[CONF_REFRESH_TOKEN] = tokens.refresh_token
        if runtime.listener_registered:
            # The update listener would otherwise reload the entry for a
            # token-only change. The coordinator already uses the new token.
            runtime.skip_next_reload = True
        hass.config_entries.async_update_entry(entry, data=data)

    client = create_api_client(
        session,
        config,
        token_update_cb=_persist_refreshed_tokens,
    )

    scan_interval = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
    try:
        scan_interval = int(scan_interval)
    except (TypeError, ValueError):
        scan_interval = DEFAULT_SCAN_INTERVAL
    scan_interval = max(MIN_SCAN_INTERVAL, min(MAX_SCAN_INTERVAL, scan_interval))

    coordinators: dict[str, FelicityDataUpdateCoordinator] = {}
    for subentry in entry.subentries.values():
        if subentry.subentry_type != SUBENTRY_PLANT:
            continue
        plant_id = str(subentry.data.get("plant_id") or "")
        if isinstance(client, FelicityApiClient):
            # ``deviceDataHistory`` takes ``dateStr`` in the hardware's local
            # time (customer, 2026-11-20); read the zone once at setup.
            await client.async_prime_plant_time_zone(plant_id)
        energy_tracker = EnergyTracker(
            hass,
            f"{entry.entry_id}_{plant_id}",
            max_gap_seconds=max(300, scan_interval),
        )
        await energy_tracker.async_load()
        coordinators[subentry.subentry_id] = FelicityDataUpdateCoordinator(
            hass,
            entry,
            subentry,
            client,
            timedelta(seconds=scan_interval),
            energy_tracker,
        )
    if not coordinators:
        _LOGGER.error("Entry %s has no plant subentry", entry.title)
        return False

    runtime = FelicityRuntimeData(
        client=client,
        coordinators=coordinators,
        writes=DeviceWriteController(client),
    )
    entry.runtime_data = runtime

    for coordinator in coordinators.values():
        await coordinator.async_config_entry_first_refresh()

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await _async_clear_statistics_after_reset(hass, entry, coordinators)
    await async_create_dashboard(hass, entry)
    entry.async_on_unload(async_watch_entity_changes(hass, entry))

    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    runtime.listener_registered = True
    return True


ENERGY_SENSOR_KEYS: Final = (
    SENSOR_SOLAR_ENERGY,
    SENSOR_GRID_IMPORT_ENERGY,
    SENSOR_GRID_EXPORT_ENERGY,
    SENSOR_BATTERY_CHARGE_ENERGY,
    SENSOR_BATTERY_DISCHARGE_ENERGY,
    SENSOR_HOME_ENERGY,
)


async def _async_clear_statistics_after_reset(
    hass: HomeAssistant,
    entry: ConfigEntry,
    coordinators: dict[str, FelicityDataUpdateCoordinator],
) -> None:
    """Delete the long-term statistics of counters that were reset once.

    A reset (``EnergyTracker.did_reset``) means the stored totals came from a
    different data source, so the old statistics are wrong as well. The
    recorder service is the only stable API across Home Assistant versions.
    """
    if not any(item.energy_tracker.did_reset for item in coordinators.values()):
        return
    try:
        recorder = _recorder_instance(hass)
    except (KeyError, RuntimeError):
        _LOGGER.debug("Recorder not running; skip clearing the statistics")
        return
    registry = er.async_get(hass)
    statistic_ids: list[str] = []
    for subentry_id in coordinators:
        for key in ENERGY_SENSOR_KEYS:
            entity_id = registry.async_get_entity_id(
                "sensor", DOMAIN, f"{subentry_id}_{key}"
            )
            if entity_id is not None:
                statistic_ids.append(entity_id)
    if not statistic_ids:
        return
    try:
        recorder.async_clear_statistics(statistic_ids)
        _LOGGER.warning(
            "Counter reset: clearing the long-term statistics of %d energy sensors",
            len(statistic_ids),
        )
    except Exception:
        _LOGGER.warning(
            "Counter reset: could not clear the energy statistics", exc_info=True
        )


async def _async_register_frontend(hass: HomeAssistant) -> None:
    """Serve the controls card and load it into the frontend once."""
    data = hass.data.setdefault(DOMAIN, {})
    if data.get("frontend_registered"):
        return
    # Entries are set up concurrently; without a lock each one would try to add
    # the same static route and aiohttp raises "route already registered".
    lock: asyncio.Lock = data.setdefault("frontend_lock", asyncio.Lock())
    async with lock:
        if data.get("frontend_registered"):
            return
        card = Path(__file__).parent / "frontend" / "felicity-controls-card.js"
        try:
            await hass.http.async_register_static_paths(
                [StaticPathConfig(CARD_URL, str(card), False)]
            )
            frontend.add_extra_js_url(hass, f"{CARD_URL}?v={VERSION}")
        except Exception:
            _LOGGER.exception("Could not register the Felicity controls card")
            return
        data["frontend_registered"] = True


def _async_register_services(hass: HomeAssistant) -> None:
    """Register the batch-write service for the dashboard Save button."""
    data = hass.data.setdefault(DOMAIN, {})
    if data.get("services_registered"):
        return

    async def _async_set_settings(call: ServiceCall) -> dict[str, Any]:
        entry = hass.config_entries.async_get_entry(str(call.data["entry_id"]))
        if entry is None or entry.domain != DOMAIN:
            raise ServiceValidationError("Unknown Felicity Energy entry")
        runtime: FelicityRuntimeData | None = entry.runtime_data
        if runtime is None:
            raise ServiceValidationError("The Felicity Energy entry is not loaded")
        plant_id = str(call.data["plant_id"])
        coordinator = next(
            (
                item
                for item in runtime.coordinators.values()
                if item.plant_id == plant_id
            ),
            None,
        )
        if coordinator is None:
            raise ServiceValidationError("Unknown plant")
        device_sn = (
            coordinator.data.device_sn if coordinator.data is not None else None
        ) or coordinator.device_sn
        if not device_sn:
            raise ServiceValidationError("The device serial is not known yet")
        try:
            result = await runtime.writes.async_write_settings(
                call.data["settings"], plant_id=plant_id, device_sn=device_sn
            )
        except FelicityWriteError as err:
            raise HomeAssistantError(str(err)) from err
        except FelicityError as err:
            raise HomeAssistantError(
                f"Felicity Cloud rejected the write: {err}"
            ) from err
        if result["changed"]:
            schedule_read_back(hass, coordinator)
        return result

    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_SETTINGS,
        _async_set_settings,
        schema=vol.Schema(
            {
                vol.Required("entry_id"): str,
                vol.Required("plant_id"): str,
                vol.Required("settings"): dict,
            }
        ),
        supports_response=SupportsResponse.ONLY,
    )
    data["services_registered"] = True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry.

    The dashboard entry is left in place: unload also runs on every reload
    (options, reauth, reconfigure), so removing it here would make the panel
    disappear and come back on each reload. Deletion happens in
    ``async_remove_entry``, and the "create dashboard" option removes it when
    switched off.
    """
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Delete persisted energy totals and dashboards when the entry is removed."""
    await async_remove_dashboard(hass, entry)
    for subentry in entry.subentries.values():
        plant_id = str(subentry.data.get("plant_id") or "")
        await EnergyTracker.async_remove(hass, f"{entry.entry_id}_{plant_id}")
        ir.async_delete_issue(
            hass,
            DOMAIN,
            f"{ISSUE_UNKNOWN_DEVICE_FAMILY}_{subentry.subentry_id}",
        )


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload only for real configuration changes.

    Refreshed OAuth2 tokens are written to entry.data by the client. Those
    updates must not reload the integration, otherwise every token refresh
    would briefly recreate all entities.
    """
    runtime: FelicityRuntimeData | None = entry.runtime_data
    if runtime is not None and runtime.skip_next_reload:
        runtime.skip_next_reload = False
        return
    await hass.config_entries.async_reload(entry.entry_id)


__all__ = [
    "DOMAIN",
    "FelicityRuntimeData",
    "async_remove_entry",
    "async_setup_entry",
    "async_unload_entry",
]
