"""The Felicity Energy integration."""

from __future__ import annotations

import asyncio
import hashlib
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any, Final

import voluptuous as vol
from homeassistant.components import frontend
from homeassistant.components.http import StaticPathConfig
from homeassistant.components.recorder import get_instance as _recorder_instance
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import (
    ConfigEntryNotReady,
    HomeAssistantError,
    ServiceValidationError,
)
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .api_cloud import (
    DemoFelicityApiClient,
    FelicityApiClient,
    FelicityClientConfig,
    FelicityError,
    FelicityNoDataError,
    FelicityOpenApiDisabledError,
    OAuth2Tokens,
    create_api_client,
)
from .const import (
    AUTH_MODE_MODBUS,
    CONF_ACCESS_TOKEN,
    CONF_AUTH_MODE,
    CONF_DEVICE_KEY,
    CONF_DEVICE_SN,
    CONF_MODBUS_DEFAULT_PROFILE,
    CONF_MODBUS_DEVICE_SUB_TYPE,
    CONF_MODBUS_DEVICE_TYPE,
    CONF_MODBUS_HOST,
    CONF_MODBUS_HUB_NAME,
    CONF_MODBUS_PORT,
    CONF_MODBUS_PROFILE,
    CONF_MODBUS_UNIT_ID,
    CONF_PLANT_ID,
    CONF_REFRESH_TOKEN,
    CONF_SCAN_INTERVAL,
    CONF_TOKEN_EXPIRES_AT,
    CONFIG_FLOW_VERSION,
    DAY_ENERGY_SENSORS,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    ISSUE_UNKNOWN_DEVICE_FAMILY,
    LEGACY_TEMPERATURE_SENSORS,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
    MONTH_ENERGY_SENSORS,
    PLATFORMS,
    SUBENTRY_MODBUS_DEVICE,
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
from .device_ref import DeviceRef
from .energy import EnergyTracker
from .entity import hub_device_info, schedule_read_back
from .modbus_link import clear_cache as modbus_clear_cache
from .modbus_write_router import ModbusWriteRouter
from .plant_coordinator import FelicityPlantCoordinator
from .provider import (
    CloudProviderAdapter,
    DemoProviderAdapter,
    create_provider,
)

_LOGGER = logging.getLogger(__name__)

SERVICE_SET_SETTINGS: Final = "set_settings"
CARD_URL: Final = f"/{DOMAIN}/felicity-controls-card.js"
ENERGY_CARD_URL: Final = f"/{DOMAIN}/felicity-energy-bar-card.js"
CONFIG_FLOW_JS_URL: Final = f"/{DOMAIN}/felicity-config-flow.js"

type FelicityClient = FelicityApiClient | DemoFelicityApiClient
type FelicityCoordinator = FelicityDataUpdateCoordinator | FelicityPlantCoordinator


@dataclass
class FelicityRuntimeData:
    """Objects shared by all platforms of one config entry.

    ``coordinators`` stays as the read-only compatibility alias used by the
    legacy cloud platforms: it maps every subentry id (device and plant for a
    Modbus entry, plant only for cloud) to its coordinator. New code prefers
    ``device_coordinators`` / ``plant_coordinators``.
    """

    client: FelicityClient | None
    provider: Any
    coordinators: dict[str, FelicityCoordinator]
    # Shared write rules (role guard, 2 writes/min/device) for all entities.
    writes: DeviceWriteController
    # One coordinator per device subentry (key: device subentry id). Empty for
    # cloud/demo, where the plant subentry owns the single coordinator.
    device_coordinators: dict[str, FelicityDataUpdateCoordinator] = field(
        default_factory=dict
    )
    # One aggregating coordinator per plant subentry (Modbus only).
    plant_coordinators: dict[str, FelicityPlantCoordinator] = field(
        default_factory=dict
    )
    listener_registered: bool = False
    skip_next_reload: bool = False

    @property
    def is_modbus(self) -> bool:
        return getattr(self.provider, "source", None) == "modbus"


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


def _scan_interval(entry: ConfigEntry) -> int:
    """Read and clamp the configured poll interval, ignoring bad values."""
    value = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
    try:
        interval = int(value)
    except (TypeError, ValueError):
        interval = DEFAULT_SCAN_INTERVAL
    return max(MIN_SCAN_INTERVAL, min(MAX_SCAN_INTERVAL, interval))


def _persist_refreshed_tokens_factory(
    hass: HomeAssistant, entry: ConfigEntry
) -> Callable[[OAuth2Tokens], None]:
    """Build the callback that stores rotated tokens without a reload loop."""

    def _persist_refreshed_tokens(tokens: OAuth2Tokens) -> None:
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

    return _persist_refreshed_tokens


async def _async_first_refresh_allow_no_data(
    coordinator: FelicityCoordinator,
) -> None:
    """First refresh that tolerates a plant without live readings yet.

    The Open API can answer normally while the inverter currently reports no
    values at all (``data: null``). That is a temporary device state, not a
    broken entry: load the entry with its entities unavailable so the
    coordinator can fill them in once the device reports again. A rejected
    endpoint (``FelicityOpenApiDisabledError``) and every other failure still
    keep the classic setup retry.
    """
    try:
        await coordinator.async_config_entry_first_refresh()
    except ConfigEntryNotReady as err:
        cause: BaseException | None = err.__cause__
        while cause is not None and not isinstance(cause, FelicityNoDataError):
            cause = cause.__cause__
        if cause is None or isinstance(cause, FelicityOpenApiDisabledError):
            raise
        _LOGGER.info(
            "Plant %s has no live readings right now; setting up the entry with "
            "unavailable entities until the device reports again",
            getattr(coordinator, "plant_id", "unknown"),
        )


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register shared frontend assets as soon as the integration is loaded.

    The custom setup dialog is injected via ``frontend.add_extra_js_url``. If
    registration waited for ``async_setup_entry``, the "Add integration" dialog
    would fall back to the plain Home Assistant form whenever no entry has been
    set up yet (for example during the very first configuration).
    """
    await _async_register_frontend(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Felicity Energy from a config entry."""
    await _async_register_frontend(hass)
    _async_register_services(hass)

    if str(entry.data.get(CONF_AUTH_MODE, "")).strip() == AUTH_MODE_MODBUS:
        runtime = await _async_setup_modbus(hass, entry)
    else:
        runtime = await _async_setup_cloud(hass, entry)
    if runtime is None:
        return False
    entry.runtime_data = runtime

    for coordinator in runtime.device_coordinators.values():
        await coordinator.async_config_entry_first_refresh()
    for coordinator in runtime.plant_coordinators.values():
        await coordinator.async_config_entry_first_refresh()
    # Cloud coordinators live only in the compatibility alias.
    if not runtime.device_coordinators and not runtime.plant_coordinators:
        for coordinator in runtime.coordinators.values():
            await _async_first_refresh_allow_no_data(coordinator)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await _async_clear_statistics_after_reset(hass, entry, runtime.coordinators)
    await async_create_dashboard(hass, entry)
    entry.async_on_unload(async_watch_entity_changes(hass, entry))

    if runtime.is_modbus and str(entry.data.get(CONF_MODBUS_HUB_NAME) or "").strip():
        # Only legacy YAML-hub entries depend on a hub Home Assistant can reload.
        _async_register_modbus_reload_listener(hass, entry, runtime)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    runtime.listener_registered = True
    return True


async def _async_setup_cloud(
    hass: HomeAssistant, entry: ConfigEntry
) -> FelicityRuntimeData | None:
    """Build the legacy one-coordinator-per-plant cloud/demo runtime."""
    config = FelicityClientConfig.from_mapping(entry.data, entry.options)
    session = async_get_clientsession(hass)
    client = create_api_client(
        session, config, token_update_cb=_persist_refreshed_tokens_factory(hass, entry)
    )
    provider = (
        DemoProviderAdapter(client)
        if isinstance(client, DemoFelicityApiClient)
        else CloudProviderAdapter(client)
    )
    scan_interval = _scan_interval(entry)
    coordinators: dict[str, FelicityCoordinator] = {}
    for subentry in entry.subentries.values():
        if subentry.subentry_type != SUBENTRY_PLANT:
            continue
        plant_id = str(subentry.data.get(CONF_PLANT_ID) or "")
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
            ref=DeviceRef(
                plant_id=plant_id,
                device_key=str(subentry.subentry_id),
                hub_name=None,
                unit_id=None,
                profile=None,
                device_sn=subentry.data.get(CONF_DEVICE_SN),
            ),
        )
    if not coordinators:
        _LOGGER.error("Entry %s has no plant subentry", entry.title)
        return None
    return FelicityRuntimeData(
        client=client,
        provider=provider,
        coordinators=coordinators,
        writes=DeviceWriteController(client),
    )


def _device_ref(entry: ConfigEntry, subentry: Any) -> DeviceRef:
    """Build the stable DeviceRef for a Modbus device subentry."""
    return DeviceRef(
        plant_id=str(subentry.data.get(CONF_PLANT_ID) or ""),
        device_key=str(subentry.subentry_id),
        hub_name=str(
            subentry.data.get(CONF_MODBUS_HUB_NAME)
            or entry.data.get(CONF_MODBUS_HUB_NAME)
            or ""
        )
        or None,
        unit_id=_as_int(subentry.data.get(CONF_MODBUS_UNIT_ID)),
        profile=subentry.data.get(CONF_MODBUS_PROFILE)
        or entry.data.get(CONF_MODBUS_DEFAULT_PROFILE),
        device_sn=subentry.data.get(CONF_DEVICE_SN),
        host=str(subentry.data.get(CONF_MODBUS_HOST) or "").strip() or None,
        port=_as_int(subentry.data.get(CONF_MODBUS_PORT)),
        device_type=_as_int(subentry.data.get(CONF_MODBUS_DEVICE_TYPE)),
        device_sub_type=_as_int(subentry.data.get(CONF_MODBUS_DEVICE_SUB_TYPE)),
    )


def _as_int(value: Any) -> int | None:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


async def _async_setup_modbus(
    hass: HomeAssistant, entry: ConfigEntry
) -> FelicityRuntimeData | None:
    """Build per-device coordinators plus per-plant aggregators for a hub."""
    session = async_get_clientsession(hass)
    provider = create_provider(hass, session, entry)
    scan_interval = timedelta(seconds=_scan_interval(entry))

    # Legacy YAML-hub entries need the hub device row before any inverter links
    # to it via via_device. Local TCP entries have no hub: they own their
    # connections and their devices hang under their plant.
    device_registry = dr.async_get(hass)
    if str(entry.data.get(CONF_MODBUS_HUB_NAME) or "").strip():
        device_registry.async_get_or_create(
            config_entry_id=entry.entry_id, **hub_device_info(entry)
        )

    device_coordinators: dict[str, FelicityDataUpdateCoordinator] = {}
    for subentry in entry.subentries.values():
        if subentry.subentry_type != SUBENTRY_MODBUS_DEVICE:
            continue
        ref = _device_ref(entry, subentry)
        tracker = EnergyTracker(
            hass,
            f"{entry.entry_id}_{ref.device_key}",
            max_gap_seconds=max(300, int(scan_interval.total_seconds())),
        )
        await tracker.async_load()
        device_coordinators[subentry.subentry_id] = FelicityDataUpdateCoordinator(
            hass,
            entry,
            subentry,
            provider,
            scan_interval,
            tracker,
            ref=ref,
        )

    plant_coordinators: dict[str, FelicityPlantCoordinator] = {}
    for subentry in entry.subentries.values():
        if subentry.subentry_type != SUBENTRY_PLANT:
            continue
        plant_id = str(subentry.data.get(CONF_PLANT_ID) or "")
        members = {
            key: coordinator
            for key, coordinator in device_coordinators.items()
            if coordinator.plant_id == plant_id
        }
        plant_coordinators[subentry.subentry_id] = FelicityPlantCoordinator(
            hass, entry, subentry, members, scan_interval
        )

    if not device_coordinators and not plant_coordinators:
        _LOGGER.error("Entry %s has neither device nor plant subentries", entry.title)
        return None

    router = ModbusWriteRouter(provider)
    return FelicityRuntimeData(
        client=None,
        provider=provider,
        coordinators={**device_coordinators, **plant_coordinators},
        writes=DeviceWriteController(None, modbus_router=router),  # type: ignore[arg-type]
        device_coordinators=device_coordinators,
        plant_coordinators=plant_coordinators,
    )


def _async_register_modbus_reload_listener(
    hass: HomeAssistant, entry: ConfigEntry, runtime: FelicityRuntimeData
) -> None:
    """Re-acquire the hub and refresh when the ``modbus.reload`` service runs.

    Home Assistant has no dedicated reload event; the service emits the generic
    ``call_service`` event, so the listener filters on domain and service. The
    hub objects are owned by Home Assistant and this listener never closes one:
    hubs are resolved fresh on every call, so dropping the local device cache
    and requesting one refresh is enough to recover.
    """

    async def _handle_reload(event: Any) -> None:
        data = event.data or {}
        if data.get("domain") != "modbus" or data.get("service") != "reload":
            return
        modbus_clear_cache()
        provider = runtime.provider
        clear_devices = getattr(provider, "clear_devices", None)
        if callable(clear_devices):
            clear_devices()
        for coordinator in runtime.device_coordinators.values():
            await coordinator.async_request_refresh()

    unsub = hass.bus.async_listen("call_service", _handle_reload)
    entry.async_on_unload(unsub)


ENERGY_SENSOR_KEYS: Final = DAY_ENERGY_SENSORS + MONTH_ENERGY_SENSORS


async def _async_clear_statistics_after_reset(
    hass: HomeAssistant,
    entry: ConfigEntry,
    coordinators: dict[str, FelicityCoordinator],
) -> None:
    """Delete the long-term statistics of counters that were reset once.

    A reset (``EnergyTracker.did_reset``) means the stored totals came from a
    different data source, so the old statistics are wrong as well. The
    recorder service is the only stable API across Home Assistant versions.
    Plant coordinators hold no energy tracker; only device/cloud coordinators
    are relevant here.
    """
    tracked = [
        item
        for item in coordinators.values()
        if isinstance(item, FelicityDataUpdateCoordinator)
    ]
    if not any(item.energy_tracker.did_reset for item in tracked):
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


def _card_cache_key(card: Path) -> str:
    """Content-based cache key so changed card code reloads in the browser."""
    digest = hashlib.sha256(card.read_bytes()).hexdigest()[:12]
    return f"{VERSION}-{digest}"


async def _async_register_frontend(hass: HomeAssistant) -> None:
    """Serve the controls card and setup dialog and load them into the frontend."""
    data = hass.data.setdefault(DOMAIN, {})
    if data.get("frontend_registered"):
        return
    # Entries are set up concurrently; without a lock each one would try to add
    # the same static route and aiohttp raises "route already registered".
    lock: asyncio.Lock = data.setdefault("frontend_lock", asyncio.Lock())
    async with lock:
        if data.get("frontend_registered"):
            return
        frontend_dir = Path(__file__).parent / "frontend"
        assets = (
            (CARD_URL, frontend_dir / "felicity-controls-card.js"),
            (ENERGY_CARD_URL, frontend_dir / "felicity-energy-bar-card.js"),
            (CONFIG_FLOW_JS_URL, frontend_dir / "felicity-config-flow.js"),
        )
        try:
            tokens = [
                await hass.async_add_executor_job(_card_cache_key, path)
                for _url, path in assets
            ]
            await hass.http.async_register_static_paths(
                [StaticPathConfig(url, str(path), False) for url, path in assets]
            )
            for (url, _path), token in zip(assets, tokens, strict=True):
                frontend.add_extra_js_url(hass, f"{url}?v={token}")
        except Exception:
            _LOGGER.exception("Could not register the Felicity frontend assets")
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

        device_key = str(call.data.get(CONF_DEVICE_KEY) or "").strip()
        plant_id = str(call.data.get(CONF_PLANT_ID) or "").strip()

        if runtime.is_modbus:
            # A Modbus hub may hold several inverters under one plant. Never
            # guess the target: without an explicit device_key no write starts.
            if not device_key:
                raise ServiceValidationError(
                    "device_key is required for a Modbus entry"
                )
            coordinator = runtime.device_coordinators.get(device_key)
            if coordinator is None:
                raise ServiceValidationError("Unknown Modbus device")
            try:
                result = await runtime.writes.async_write_settings_for(
                    call.data["settings"], ref=coordinator.ref
                )
            except FelicityWriteError as err:
                raise HomeAssistantError(str(err)) from err
            except FelicityError as err:
                raise HomeAssistantError(
                    f"Modbus device rejected the write: {err}"
                ) from err
            if result["changed"]:
                schedule_read_back(hass, coordinator)
            return result

        # Cloud/demo keep the historic plant_id target.
        if not plant_id:
            raise ServiceValidationError("plant_id is required for a cloud entry")
        coordinator = next(
            (
                item
                for item in runtime.coordinators.values()
                if getattr(item, "plant_id", None) == plant_id
            ),
            None,
        )
        if coordinator is None:
            raise ServiceValidationError("Unknown plant")
        device_sn = (
            coordinator.data.device_sn if coordinator.data is not None else None
        ) or getattr(coordinator, "device_sn", None)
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
                vol.Optional(CONF_PLANT_ID): str,
                vol.Optional(CONF_DEVICE_KEY): str,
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

    Local Modbus TCP connections are owned by this integration, so they are
    closed here before the platforms go away.
    """
    runtime: FelicityRuntimeData | None = entry.runtime_data
    close_provider = getattr(getattr(runtime, "provider", None), "async_close", None)
    if callable(close_provider):
        await close_provider()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_cleanup_subentry(
    hass: HomeAssistant, entry: ConfigEntry, subentry: Any
) -> None:
    """Remove the persisted state that belongs to one subentry.

    Device subentries persist energy under ``entry_id + device_key``; plant
    subentries (cloud and Modbus) still use ``entry_id + plant_id``. Entity and
    Device Registry rows are removed by Home Assistant from the subentry id.
    """
    storage_key = (
        f"{entry.entry_id}_{subentry.subentry_id}"
        if subentry.subentry_type == SUBENTRY_MODBUS_DEVICE
        else f"{entry.entry_id}_{subentry.data.get(CONF_PLANT_ID) or ''}"
    )
    await EnergyTracker.async_remove(hass, storage_key)
    ir.async_delete_issue(
        hass,
        DOMAIN,
        f"{ISSUE_UNKNOWN_DEVICE_FAMILY}_{subentry.subentry_id}",
    )


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Delete persisted energy totals and dashboards when the entry is removed."""
    await async_remove_dashboard(hass, entry)
    for subentry in entry.subentries.values():
        await async_cleanup_subentry(hass, entry, subentry)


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
    "async_cleanup_subentry",
    "async_remove_entry",
    "async_setup_entry",
    "async_unload_entry",
]
