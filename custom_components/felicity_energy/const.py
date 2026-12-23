"""Constants for the Felicity Energy integration."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from datetime import timedelta
from typing import Any, Final

DOMAIN: Final = "felicity_energy"
NAME: Final = "Felicity Energy"
VERSION: Final = "0.19.1"

# Configuration keys ---------------------------------------------------------
CONF_AUTH_MODE: Final = "auth_mode"
CONF_ACCESS_TOKEN: Final = "access_token"
CONF_REFRESH_TOKEN: Final = "refresh_token"
CONF_TOKEN_EXPIRES_AT: Final = "token_expires_at"
CONF_REF_TOKEN_EXPIRES_AT: Final = "ref_token_expires_at"
CONF_SERVER: Final = "server"
CONF_API_BASE_URL: Final = "api_base_url"
CONF_OPEN_API_BASE_URL: Final = "open_api_base_url"
CONF_OPEN_API_DATA_BASE_URL: Final = "open_api_data_base_url"
CONF_DEVICE_SN: Final = "device_sn"
CONF_PLANT_ID: Final = "plant_id"
CONF_GRID_POWER_SIGN: Final = "grid_power_sign"
CONF_SCAN_INTERVAL: Final = "scan_interval"
CONF_CREATE_DASHBOARD: Final = "create_dashboard"
# Opt-in for the write path (select/number entities). Default off: an update
# must never turn a read-only installation into one that can send commands.
CONF_ENABLE_CONTROLS: Final = "enable_controls"

# Config-entry subentry type: one subentry per plant (customer scope).
SUBENTRY_PLANT: Final = "plant"

# Configuration keys (login mode) --------------------------------------------
CONF_USERNAME: Final = "username"
# The login credential of this integration is the Open API password Felicity
# issues per account (``openApiPassword``); the FSolar app password is a
# different value and is rejected by ``POST /openApi/sec/login``.
CONF_PASSWORD: Final = "password"

# Authentication modes -------------------------------------------------------
AUTH_MODE_DEMO: Final = "demo"
AUTH_MODE_LOGIN: Final = "login"
AUTH_MODES: Final = (AUTH_MODE_LOGIN, AUTH_MODE_DEMO)

# Bumped when the config-entry data or the unique_id scheme changes; read by
# __init__.async_migrate_entry and ConfigFlow.VERSION.
CONFIG_FLOW_VERSION: Final = 5

# Sign conventions -----------------------------------------------------------
GRID_SIGN_POSITIVE_IMPORT: Final = "positive_import"
GRID_SIGN_POSITIVE_EXPORT: Final = "positive_export"
GRID_POWER_SIGNS: Final = (
    GRID_SIGN_POSITIVE_IMPORT,
    GRID_SIGN_POSITIVE_EXPORT,
)

# Defaults -------------------------------------------------------------------
DEFAULT_API_BASE_URL: Final = "https://shine-api.felicitysolar.com"
OPEN_API_BASE_URL: Final = "https://open-api.felicitysolar.com"

# Host for the ``/openApi/**`` data calls. The customer named ``open-api`` as the
# real host (2026-11-12), but that host answers ``401`` for data calls in
# practice while ``shine-api`` works, so the switch stays here as a one-liner
# until an enabled account verifies it (OPEN_API_QUESTIONS.md §13). The value
# below is the International node; ``resolve_server`` returns the node's own
# legacy host for every other node.
OPEN_API_DATA_BASE_URL: Final = DEFAULT_API_BASE_URL

# Cloud nodes ----------------------------------------------------------------
# Felicity serves the same API from two nodes and the account decides which one
# answers (Felicity "Base URL / Choose Your Node", 2026-12-04): the
# International node for every country that is not listed for Europe, and the
# Europe node for the European ones. Each node pairs the data host
# (``shine-api``, which serves ``/openApi/data/**``) with the login host
# (``open-api``); both EU hosts answer with the same gateway responses as the
# international pair, so the node selects the whole set.
SERVER_INTERNATIONAL: Final = "international"
SERVER_EUROPE: Final = "europe"
SERVERS: Final = (SERVER_INTERNATIONAL, SERVER_EUROPE)
DEFAULT_SERVER: Final = SERVER_INTERNATIONAL
EU_API_BASE_URL: Final = "https://shine-api-eu.felicitysolar.com"
EU_OPEN_API_BASE_URL: Final = "https://open-api-eu.felicitysolar.com"
# Node -> (data host, login/refresh host).
SERVER_ENDPOINTS: Final[Mapping[str, tuple[str, str]]] = {
    SERVER_INTERNATIONAL: (DEFAULT_API_BASE_URL, OPEN_API_BASE_URL),
    SERVER_EUROPE: (EU_API_BASE_URL, EU_OPEN_API_BASE_URL),
}
# Node -> value of the ``Node`` header. The current FSolar web client sends it
# on every request (``rw = {INTERNATIONAL: "INT", EUROPE: "EU"}`` in its
# bundle). Since the node rollout of 2026-12 the cloud refuses accounts from a
# client without it and answers the login with code 1006062 ("please update your
# app").
SERVER_NODE_CODES: Final[Mapping[str, str]] = {
    SERVER_INTERNATIONAL: "INT",
    SERVER_EUROPE: "EU",
}

DEFAULT_SCAN_INTERVAL: Final = 60
MIN_SCAN_INTERVAL: Final = 30
MAX_SCAN_INTERVAL: Final = 900
DEFAULT_TIMEOUT: Final = 20
TOKEN_REFRESH_MARGIN: Final = 60

# Platforms ------------------------------------------------------------------
PLATFORMS: Final = ("sensor", "binary_sensor", "select", "number")

# Entity keys ----------------------------------------------------------------
BINARY_SENSOR_PROBLEM: Final = "problem"
SENSOR_SOLAR_GENERATION_POWER: Final = "solar_generation_power"
SENSOR_BATTERY_SOC: Final = "battery_soc"
SENSOR_BATTERY_POWER: Final = "battery_power"
SENSOR_GRID_POWER: Final = "grid_power"
SENSOR_HOME_POWER: Final = "home_power"
SENSOR_SOLAR_ENERGY: Final = "solar_energy"
SENSOR_GRID_IMPORT_ENERGY: Final = "grid_import_energy"
SENSOR_GRID_EXPORT_ENERGY: Final = "grid_export_energy"
SENSOR_BATTERY_CHARGE_ENERGY: Final = "battery_charge_energy"
SENSOR_BATTERY_DISCHARGE_ENERGY: Final = "battery_discharge_energy"
SENSOR_HOME_ENERGY: Final = "home_energy"

# Diagnostic sensors fed by the Open API (deviceDataBasic / deviceSetting).
SENSOR_LAST_FAULT: Final = "last_fault"
SENSOR_COLLECTOR_SN: Final = "collector_sn"
SENSOR_DEVICE_STATUS: Final = "device_status"
SENSOR_DEVICE_MODEL: Final = "device_model"
SENSOR_FIRMWARE_VERSION: Final = "firmware_version"
SENSOR_RATED_POWER: Final = "rated_power"
SENSOR_OPERATED_MODE: Final = "operated_mode"
SENSOR_GRID_AUTO_START_CHARGE_SOC: Final = "grid_auto_start_charge_soc"
SENSOR_GRID_AUTO_EXIT_CHARGE_SOC: Final = "grid_auto_exit_charge_soc"
SENSOR_GEN_AUTO_START_CHARGE_SOC: Final = "gen_auto_start_charge_soc"
SENSOR_GEN_AUTO_EXIT_CHARGE_SOC: Final = "gen_auto_exit_charge_soc"
SENSOR_BATTERY_MAX_CHARGED_CURRENT: Final = "battery_max_charged_current"
SENSOR_BATTERY_MAX_DISCHARGE_CURRENT: Final = "battery_max_discharge_current"

# Plant totals: the sum over all inverters of one plant (separate device).
SENSOR_PLANT_SOLAR_POWER: Final = "plant_solar_power"
SENSOR_PLANT_GRID_POWER: Final = "plant_grid_power"
SENSOR_PLANT_BATTERY_POWER: Final = "plant_battery_power"
SENSOR_PLANT_HOME_POWER: Final = "plant_home_power"
SENSOR_PLANT_BATTERY_SOC: Final = "plant_battery_soc"

# Temperatures (deviceDataHistory, °C). Customer-confirmed 2026-11-19:
# tempMax is the inverter's heat sink, tempMin its ambient reading - not a
# battery pack and not a min/max pair of one value.
SENSOR_HEAT_SINK_TEMP: Final = "heat_sink_temp"
SENSOR_AMBIENT_TEMP: Final = "ambient_temp"

# Temperature entities of the unreleased 0.13.5 draft that migration 5
# removes: devTempMax/devTempMin are not delivered by the T-REX at all, and
# tempMax/tempMin were mislabelled as battery values.
LEGACY_TEMPERATURE_SENSORS: Final = (
    "inverter_temp_max",
    "inverter_temp_min",
    "battery_temp_max",
    "battery_temp_min",
)

# Write path (opt-in, deviceSetting POST). The keys match the read-side sensor
# keys so translations stay symmetrical; the unique_id gets a platform prefix.
SELECT_OPERATED_MODE: Final = "operated_mode"
NUMBER_GRID_AUTO_START_CHARGE_SOC: Final = "grid_auto_start_charge_soc"
NUMBER_GRID_AUTO_EXIT_CHARGE_SOC: Final = "grid_auto_exit_charge_soc"
NUMBER_GEN_AUTO_START_CHARGE_SOC: Final = "gen_auto_start_charge_soc"
NUMBER_GEN_AUTO_EXIT_CHARGE_SOC: Final = "gen_auto_exit_charge_soc"
NUMBER_BATTERY_MAX_CHARGED_CURRENT: Final = "battery_max_charged_current"
NUMBER_BATTERY_MAX_DISCHARGE_CURRENT: Final = "battery_max_discharge_current"

# Repair issue created when the control entities meet a model family whose
# operating-mode labels are not confirmed.
ISSUE_UNKNOWN_DEVICE_FAMILY: Final = "unknown_device_family"

# Write rules confirmed by the customer on 2026-11-13
# (docs/OPEN_API_QUESTIONS.md §14).
WRITE_LIMIT_PER_WINDOW: Final = 2
WRITE_WINDOW_SECONDS: Final = 60
WRITE_READ_BACK_SECONDS: Final = 30
DEVICE_ROLE_CACHE_SECONDS: Final = 300
# The plant totals poll every inverter; they refresh less often than the
# single device snapshot to keep the request count low.
PLANT_TOTALS_INTERVAL: Final = 300
SETTING_PARAMS_CACHE_SECONDS: Final = 3600

# API paths (documented /openApi/** only; the legacy /device/** and
# /plant/** endpoints were withdrawn on 2026-12-08) -------------------------
API_OPEN_LOGIN: Final = "/openApi/sec/login"
API_OPEN_REFRESH_TOKEN: Final = "/openApi/sec/refreshToken"

# Open API paths (authenticated with the token from /openApi/sec/login).
# Collected from the Felicity Solar customer on 2026-11-02. The exact response
# payloads are still pending; see docs/OPEN_API_CONTRACT.md.
API_OPEN_PLANTS: Final = "/openApi/plants/list"
API_OPEN_PLANT_POWER: Final = "/openApi/data/plantPowerData/{plant_id}"
API_OPEN_PLANT_ENERGY: Final = "/openApi/data/plantDataEnergy"
API_OPEN_DEVICES: Final = "/openApi/devices/list"
# The customer wrote "DeviceDataBasic" in prose and "deviceDataBasic" in the
# path list; the spelling is confirmed once we have a sample response.
API_OPEN_DEVICE_BASIC: Final = "/openApi/data/deviceDataBasic/{device_sn}"
API_OPEN_DEVICE_POWER: Final = "/openApi/data/devicePowerData/{device_sn}"
API_OPEN_DEVICE_ENERGY: Final = "/openApi/data/deviceDataEnergy"
API_OPEN_DEVICE_HISTORY: Final = "/openApi/data/deviceDataHistory/{device_sn}"
API_OPEN_DEVICE_SETTING_PARAMS: Final = "/openApi/cmd/deviceSetting/params"
API_OPEN_DEVICE_SETTING: Final = "/openApi/cmd/deviceSetting"
# The mapping specification (2026-11-10) adds a read direction on the same
# resource: GET returns the current values, POST writes them. The integration
# is read-only, so only the GET is implemented.
API_OPEN_DEVICE_SETTING_READ: Final = "/openApi/cmd/deviceSetting/{device_sn}"
# Alarms and faults of one device; returns a plain array (customer doc 2026-11-12).
API_OPEN_DEVICE_WARN: Final = "/openApi/data/deviceDataWarn/{device_sn}"


# Device types / models ------------------------------------------------------
BATTERY_DEVICE_TYPES: Final = {"BP"}
INVERTER_DEVICE_TYPES: Final = {
    "OG",
    "INV",
    "IV",
    "INVERTER",
    "HYBRID",
    "MIC",
    "MICRO_INVERTER",
    "MICRO_STORAGE_IN_ONE",
}
INVERTER_MODEL_PREFIXES: Final = ("IV", "IVGM", "IVEM", "IVPM")

# Update interval ------------------------------------------------------------
DEFAULT_UPDATE_INTERVAL: Final = timedelta(seconds=DEFAULT_SCAN_INTERVAL)


def resolve_server(server: str | None) -> tuple[str, str, str]:
    """Return the base URLs of one node: legacy, Open API, Open API data.

    Unknown or missing values fall back to the International node, so an entry
    written before the node selection existed keeps working unchanged. The data
    host is the node's legacy host because ``/openApi/**`` data calls answer
    ``401`` on the ``open-api`` host (see ``OPEN_API_DATA_BASE_URL``).
    """
    api_base, open_api_base = SERVER_ENDPOINTS.get(
        server or DEFAULT_SERVER, SERVER_ENDPOINTS[DEFAULT_SERVER]
    )
    return api_base, open_api_base, api_base


def node_code(server: str | None) -> str:
    """Return the ``Node`` header value of a node (``INT`` when unknown).

    The cloud resolves accounts per node, so the header has to match the host
    the request goes to. Unknown values fall back to International, exactly
    like ``resolve_server``.
    """
    return SERVER_NODE_CODES.get(
        server or DEFAULT_SERVER, SERVER_NODE_CODES[DEFAULT_SERVER]
    )


def account_fingerprint(auth_mode: str, data: Mapping[str, Any]) -> str:
    """Stable, non-reversible unique id for an account.

    Only stable values are used: the access token changes on every login and
    would defeat duplicate detection. The config flow and the entry migration
    both call this, so they always produce the same id. The node is part of the
    seed: the same e-mail may hold one account per node, and those are two
    different entries.
    """
    api_base = str(
        data.get(CONF_API_BASE_URL) or resolve_server(data.get(CONF_SERVER))[0]
    ).rstrip("/")
    # E-mail addresses are case-insensitive; without normalising,
    # Test@example.com and test@example.com would create two entries.
    username = str(data.get(CONF_USERNAME) or "").strip().lower()
    seed = f"{api_base}|{username}"
    return f"{auth_mode}_{hashlib.sha256(seed.encode()).hexdigest()[:16]}"


def entry_fingerprint(auth_mode: str, data: Mapping[str, Any]) -> str:
    """Unique id for one inverter of an account.

    One entry per inverter, so the serial number is part of the id. Entries
    without a serial (demo, or a login entry that never resolved one) keep the
    account fingerprint so they stay unique per account.
    """
    base = account_fingerprint(auth_mode, data)
    # Serials are compared case-insensitively: a login that reports the same
    # device in a different case must not mint a second entry.
    serial = str(data.get(CONF_DEVICE_SN) or "").strip().upper()
    return f"{base}:{serial}" if serial else base
