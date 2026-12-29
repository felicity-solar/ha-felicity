"""Async client for the Felicity Solar cloud API.

The client is intentionally Home Assistant agnostic: it receives an
``aiohttp.ClientSession`` and plain configuration values.  This keeps the
parsing and error handling testable without a running Home Assistant instance.

Felicity serves the documented Open API from two nodes (International and
Europe). Only ``/openApi/**`` is used — the legacy ``/device/**`` endpoints were
withdrawn by the vendor on 2026-12-08:

* ``POST /openApi/sec/login`` exchanges the RSA-encrypted account password for
  an access/refresh token pair.
* Authenticated calls use ``Authorization: Bearer_<jwt>``.
* Live values come from ``/openApi/data/devicePowerData/{sn}``; running state
  (``workMode``) and the report timestamp from ``deviceDataHistory``.

The access token is refreshed proactively via ``/openApi/sec/refreshToken``
before it expires. Account passwords are used once for the login, encrypted for
transport, and never stored or logged.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import math
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, tzinfo
from typing import Any, Final, Literal, NoReturn
from urllib.parse import quote, urljoin

import aiohttp

from .const import (
    API_OPEN_DEVICE_BASIC,
    API_OPEN_DEVICE_ENERGY,
    API_OPEN_DEVICE_HISTORY,
    API_OPEN_DEVICE_POWER,
    API_OPEN_DEVICE_SETTING,
    API_OPEN_DEVICE_SETTING_PARAMS,
    API_OPEN_DEVICE_SETTING_READ,
    API_OPEN_DEVICE_WARN,
    API_OPEN_DEVICES,
    API_OPEN_LOGIN,
    API_OPEN_PLANT_ENERGY,
    API_OPEN_PLANT_POWER,
    API_OPEN_PLANTS,
    API_OPEN_REFRESH_TOKEN,
    AUTH_MODE_DEMO,
    AUTH_MODE_LOGIN,
    AUTH_MODES,
    BATTERY_DEVICE_TYPES,
    CONF_ACCESS_TOKEN,
    CONF_API_BASE_URL,
    CONF_AUTH_MODE,
    CONF_DEVICE_SN,
    CONF_GRID_POWER_SIGN,
    CONF_OPEN_API_BASE_URL,
    CONF_PLANT_ID,
    CONF_REFRESH_TOKEN,
    CONF_SERVER,
    CONF_TOKEN_EXPIRES_AT,
    DEFAULT_API_BASE_URL,
    DEFAULT_TIMEOUT,
    GRID_SIGN_POSITIVE_EXPORT,
    GRID_SIGN_POSITIVE_IMPORT,
    INVERTER_DEVICE_TYPES,
    INVERTER_MODEL_PREFIXES,
    OPEN_API_BASE_URL,
    OPEN_API_DATA_BASE_URL,
    TOKEN_REFRESH_MARGIN,
    node_code,
    resolve_server,
)
from .open_api import (
    DEVICE_STATUS_NORMAL,
    DeviceEnergy,
    DevicePower,
    DeviceRole,
    DeviceSetting,
    DeviceTemps,
    DeviceWarn,
    OpenApiDevice,
    Plant,
    PlantEnergy,
    PlantPower,
    PlantTotals,
    SettingParams,
    combine_plant_powers,
    history_records,
    parse_device_basic,
    parse_device_energy,
    parse_device_history,
    parse_device_power,
    parse_device_setting,
    parse_device_warns,
    parse_devices,
    parse_plant_day_energy,
    parse_plant_energy,
    parse_plant_power,
    parse_plants,
    parse_setting_params,
    resolve_grid_power,
)
from .parsing import clean_text as _clean_text
from .parsing import parse_utc_offset as _parse_utc_offset

_LOGGER = logging.getLogger(__name__)


_TRUE_CODES: Final = {"0", "200", "1000000"}
_AUTH_CODES: Final = {"401", "403", "4010000", "1000004", "1000005", "998"}

# Business error families of the login (observed 2026-11-11, HTTP 200):
# 1002001 unknown user, 1002006 wrong password, 2002006 missing credentials.
# They describe the submitted credentials, not a broken API. The last digit is
# not stable — after repeated wrong passwords the cloud answered 10020061 — so
# the families are matched instead of exact codes.
_CREDENTIAL_ERROR_PREFIXES: Final = ("100200", "200200")

# The cloud refuses a client generation that predates the node rollout
# (2026-12): "Due to an upgrade of the Fsolar server, please update your app to
# the latest version." Reported by the customer on 2026-12-07 for an existing
# account against v0.14.1.
_CLIENT_UPGRADE_CODES: Final = {"1006062"}

# "RSA ciphertext error": the cloud could not decrypt the password. Either the
# public key changed or the encryption scheme drifted — an integration problem,
# never a wrong password (probe 2026-12-09: plaintext password answers this).
_RSA_ERROR_CODES: Final = {"10010027"}

# Labels of the per-device Open API records, used for the permission-denial
# bookkeeping and the warning log (the paths themselves live in const.py).
_OpenApiEndpoint = Literal[
    "devicePowerData",
    "deviceDataBasic",
    "deviceSetting",
    "deviceWarn",
    "deviceHistory",
    "plantsList",
    "devicesList",
    "plantPowerData",
]


# The error hierarchy and FelicitySnapshot now live in ``models.py`` so that
# cloud and Modbus share one data contract.  Re-exported here to keep every
# existing ``from .api_cloud import ...`` working unchanged.
from .models import (  # noqa: E402
    FelicityApiError,
    FelicityAuthError,
    FelicityClientUpgradeRequired,
    FelicityConnectionError,
    FelicityError,
    FelicityNoDataError,
    FelicityOpenApiAccessError,
    FelicityOpenApiDisabledError,
    FelicitySnapshot,
)

__all__ = [
    "FelicityApiClient",
    "FelicityApiError",
    "FelicityAuthError",
    "FelicityClientConfig",
    "FelicityClientUpgradeRequired",
    "FelicityConnectionError",
    "FelicityError",
    "FelicityNoDataError",
    "FelicityOpenApiAccessError",
    "FelicityOpenApiDisabledError",
    "FelicitySnapshot",
    "LoginResult",
    "OAuth2Tokens",
    "PlantCandidate",
    "PlantDevice",
    "async_login",
    "create_api_client",
]


@dataclass(slots=True)
class OAuth2Tokens:
    """Access and refresh tokens kept in memory."""

    access_token: str
    refresh_token: str | None = None
    expires_at: float | None = None
    token_type: str = "Bearer"


@dataclass(slots=True, frozen=True)
class FelicityClientConfig:
    """Immutable client configuration derived from a config entry."""

    auth_mode: str
    api_base_url: str = DEFAULT_API_BASE_URL
    open_api_base_url: str = OPEN_API_BASE_URL
    # Host for the ``/openApi/**`` data calls (see const.OPEN_API_DATA_BASE_URL).
    open_api_data_base_url: str = OPEN_API_DATA_BASE_URL
    # ``Node`` header of the selected node (see const.SERVER_NODE_CODES).
    node: str = "INT"
    access_token: str | None = None
    refresh_token: str | None = None
    token_expires_at: float | None = None
    device_sn: str | None = None
    plant_id: str | None = None
    grid_power_sign: str = GRID_SIGN_POSITIVE_IMPORT

    @classmethod
    def from_mapping(
        cls, data: Mapping[str, Any], options: Mapping[str, Any] | None = None
    ) -> FelicityClientConfig:
        """Build a config object from a config entry data/options mapping."""
        merged: dict[str, Any] = {**dict(data), **dict(options or {})}
        # Entries written before 2026-11 stored the millisecond value as is, so
        # the value is always normalised on the way in.
        expires_at = _to_epoch_seconds(merged.get(CONF_TOKEN_EXPIRES_AT))

        grid_sign = str(merged.get(CONF_GRID_POWER_SIGN, GRID_SIGN_POSITIVE_IMPORT))
        if grid_sign not in (GRID_SIGN_POSITIVE_IMPORT, GRID_SIGN_POSITIVE_EXPORT):
            grid_sign = GRID_SIGN_POSITIVE_IMPORT

        # A missing or unknown mode must never turn a credential-bearing entry
        # into the Demo client (that would fabricate values).
        auth_mode = str(merged.get(CONF_AUTH_MODE, "")).strip()
        if auth_mode not in AUTH_MODES:
            # Demo is only ever used when it was explicitly selected. Anything
            # else must go through the real client so a missing or invalid token
            # ends in reauth instead of simulated values.
            auth_mode = AUTH_MODE_LOGIN
        open_api_base_url = str(
            merged.get(CONF_OPEN_API_BASE_URL)
            or resolve_server(merged.get(CONF_SERVER))[1]
        ).rstrip("/")
        return cls(
            auth_mode=auth_mode,
            api_base_url=str(
                merged.get(CONF_API_BASE_URL)
                or resolve_server(merged.get(CONF_SERVER))[0]
            ).rstrip("/"),
            open_api_base_url=open_api_base_url,
            # All /openApi/** calls share the node's open-api host; a legacy
            # stored open_api_data_base_url (shine-api) must not override it.
            open_api_data_base_url=open_api_base_url,
            node=node_code(merged.get(CONF_SERVER)),
            access_token=_clean_text(merged.get(CONF_ACCESS_TOKEN)),
            refresh_token=_clean_text(merged.get(CONF_REFRESH_TOKEN)),
            token_expires_at=expires_at,
            device_sn=_clean_text(merged.get(CONF_DEVICE_SN)),
            plant_id=_clean_text(merged.get(CONF_PLANT_ID)),
            grid_power_sign=grid_sign,
        )


@dataclass(slots=True, frozen=True)
class PlantDevice:
    """One device of a plant as returned by ``devices/list``."""

    device_sn: str
    model: str | None = None
    role: DeviceRole | None = None
    device_type: str | None = None


@dataclass(slots=True, frozen=True)
class PlantCandidate:
    """One plant the user may connect, with its master/stand-alone device."""

    plant_id: str
    plant_name: str | None = None
    device_sn: str | None = None
    device_model: str | None = None
    # Inverters and batteries of the plant as ``devices/list`` returned them.
    # The dialog names the plant size with this count; it is never guessed.
    device_count: int = 1
    is_parallel: bool = False
    # Device rows for the selection dialog (role/model/serial); empty when the
    # caller only built the candidate from a single device.
    devices: tuple[PlantDevice, ...] = ()

    @property
    def label(self) -> str:
        """Human readable label for the selection list.

        The dialog can only show one line per plant, so the size ends up in
        that line: ``3x master/slave`` for a parallel plant with three
        devices. The count alone is shown when the roles are unknown.
        """
        parts = [self.plant_name or self.plant_id]
        if self.device_count > 1:
            size = f"{self.device_count}x"
            parts.append(f"{size} master/slave" if self.is_parallel else size)
        if self.device_model:
            parts.append(self.device_model)
        if self.device_sn:
            parts.append(self.device_sn)
        return " · ".join(parts)


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------


def _to_epoch_seconds(value: Any) -> int | None:
    """Normalise a Felicity timestamp to epoch seconds.

    The cloud returns 13-digit millisecond timestamps (`tokenExpireTime`).
    Storing them as seconds made the proactive refresh compare milliseconds
    against seconds, so it never triggered.

    Returns None for missing or unusable input instead of a zero sentinel.
    """
    try:
        raw = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(raw) or raw <= 0:
        return None
    if raw > 1e11:
        return int(raw / 1000)
    return int(raw)


def _as_float(value: Any) -> float | None:
    """Parse a cloud number without inventing a zero for invalid input."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        text = _clean_text(value)
        if text is None:
            return None
        try:
            number = float(text)
        except (TypeError, ValueError):
            try:
                number = float(text.replace(",", "."))
            except (TypeError, ValueError):
                return None
    if not math.isfinite(number):
        return None
    return number


def _unwrap_envelope(payload: Any) -> Any:
    """Validate the Felicity/Deye response envelope and return its data."""
    if not isinstance(payload, Mapping):
        raise FelicityApiError("Felicity API returned no JSON object")

    success = payload.get("success")
    code = payload.get("code")
    message = str(payload.get("message") or payload.get("msg") or "").strip()

    if success is False:
        if _looks_like_auth_error(code, message):
            raise FelicityAuthError(message or "Authentication failed")
        raise FelicityApiError(message or "Felicity API reported an error")

    if code is not None and str(code) not in _TRUE_CODES:
        if _looks_like_auth_error(code, message):
            raise FelicityAuthError(message or "Authentication failed")
        raise FelicityApiError(message or f"Felicity API error {code}")

    data = payload.get("data")
    return data if data is not None else payload


_REDACTED = "<redacted>"
_SENSITIVE_KEYS: Final = frozenset(
    {
        "authorization",
        "password",
        "openapipassword",
        "token",
        "accesstoken",
        "refreshtoken",
        "secret",
        "client_secret",
    }
)


def _redact_mapping(data: Mapping[str, Any]) -> dict[str, Any]:
    """Return a copy with credentials removed for safe debug logging."""
    result: dict[str, Any] = {}
    for key, value in data.items():
        if str(key).lower() in _SENSITIVE_KEYS:
            result[key] = _REDACTED
        elif isinstance(value, Mapping):
            result[key] = _redact_mapping(value)
        else:
            result[key] = value
    return result


def _redact_body(text: str | None) -> str:
    """Return a bounded, redacted response body for debug logging."""
    if not text:
        return ""
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return text[:500]
    if isinstance(parsed, Mapping):
        return json.dumps(_redact_mapping(parsed), ensure_ascii=False)[:500]
    return text[:500]


def _log_open_api_failure(
    *,
    method: str,
    url: str,
    headers: Mapping[str, Any],
    params: Mapping[str, Any] | None,
    json_body: Mapping[str, Any] | None,
    status: int | None = None,
    text: str | None = None,
) -> None:
    """Log the exact parameters of a failed Open API request, without secrets."""
    safe_headers = {
        key: ("Bearer_<redacted>" if key.lower() == "authorization" else value)
        for key, value in headers.items()
    }
    _LOGGER.debug(
        "Felicity Open API request failed: method=%s url=%s headers=%s "
        "params=%s body=%s status=%s response=%s",
        method,
        url,
        safe_headers,
        _redact_mapping(params) if params is not None else None,
        _redact_mapping(json_body) if json_body is not None else None,
        status,
        _redact_body(text),
    )


def _contains_any(message: str, phrases: tuple[str, ...]) -> bool:
    """Return True when the lower-cased message contains one of the phrases."""
    lowered = message.lower()
    return any(phrase in lowered for phrase in phrases)


def _looks_like_auth_error(code: Any, message: str) -> bool:
    """Return True for token/authorisation failures."""
    if str(code) in _AUTH_CODES:
        return True
    return _contains_any(
        message,
        (
            "token",
            "login",
            "authenticat",
            "unauthori",
            "forbidden",
            "expired",
        ),
    )


def _looks_like_credential_error(code: Any, message: str) -> bool:
    """Return True when a login envelope blames the submitted credentials.

    The login endpoint answers HTTP 200 with a business envelope. A rejected login
    carries a code family like 1002xx ("Wrong password", "User does not exist")
    or 2002xx (validation) and the reason in ``message``/``data``. Those are user
    input errors, not an unexpected API answer, so the flow must show
    ``invalid_auth`` instead of ``api_error``.

    The phrase list deliberately contains credential wording only: a cloud
    message such as "Login service temporarily unavailable" must stay an API
    error instead of blaming the user.
    """
    text_code = str(code)
    if text_code in _AUTH_CODES or text_code.startswith(_CREDENTIAL_ERROR_PREFIXES):
        return True
    return _contains_any(
        message,
        (
            "wrong password",
            "incorrect password",
            "invalid password",
            "password expired",
            "invalid credentials",
            "credentials rejected",
            "user does not exist",
            "user not exist",
            "no such user",
            "unknown user",
            "invalid username",
            "captcha",
            "verification code",
        ),
    )


def _login_reason(body: Mapping[str, Any]) -> str:
    """Return the cloud's explanation from a login envelope.

    The API puts it in ``message`` (occasionally ``msg``). A rejected login
    often repeats the text in ``data``, because that field then carries the
    error string instead of the credential object. Without this fallback a
    future error code whose text only lives in ``data`` would be classified as
    an unexpected API error again — the very bug this mapping fixes.
    """
    for key in ("message", "msg"):
        text = _clean_text(body.get(key))
        if text:
            return text
    data = body.get("data")
    if isinstance(data, str):
        return _clean_text(data) or ""
    return ""


def _redact(text: str, secrets: tuple[str, ...], limit: int = 120) -> str:
    """Strip credentials from a cloud message before it is logged or raised.

    Cloud error texts are data we do not control. If one ever echoes the
    submitted value, it must not reach the log (AGENTS §3.2). Secrets are
    replaced longest-first: a short secret that is a substring of a longer one
    would otherwise cut the longer one apart and leave its tail in the text.
    """
    safe = text
    for secret in sorted((item for item in secrets if item), key=len, reverse=True):
        safe = safe.replace(secret, "***")
    return safe[:limit]


def _raise_login_rejection(
    code: Any,
    message: str,
    *,
    label: str,
    success_false: bool,
    secrets: tuple[str, ...] = (),
) -> NoReturn:
    """Log a rejected login envelope and raise the matching error.

    One implementation for both login steps, so they cannot drift apart.
    Everything that points at the submitted credentials becomes
    ``FelicityAuthError`` (``invalid_auth``); a refusal without any code on a
    credential-only endpoint counts as well. Server-side business errors stay
    ``FelicityApiError`` (``api_error``), except the client-generation refusal
    (1006062) which gets its own type.
    """
    safe = _redact(message, secrets)
    if str(code) in _RSA_ERROR_CODES:
        _LOGGER.error(
            "%s could not decrypt the RSA-encrypted password (code=%s); the "
            "public key or the padding scheme changed",
            label,
            code,
        )
        detail = f": {safe}" if safe else ""
        raise FelicityApiError(f"{label} rejected the encrypted password{detail}")
    if str(code) in _CLIENT_UPGRADE_CODES:
        # The message is a server sentence ("update your app"); only the code
        # is logged, in line with the redaction rule.
        _LOGGER.warning(
            "%s requires a newer client generation (code=%s); check the node "
            "and the integration version",
            label,
            code,
        )
        raise FelicityClientUpgradeRequired(safe or f"{label} requires a newer client")
    _LOGGER.warning(
        "%s rejected the login (code=%s, message=%s)", label, code, safe or "-"
    )
    if _looks_like_credential_error(code, message) or (success_false and code is None):
        raise FelicityAuthError(safe or f"Invalid {label} credentials")
    raise FelicityApiError(safe or f"{label} login failed (code {code})")


def _open_device_is_inverter(device: OpenApiDevice) -> bool:
    """Return True for an inverter of ``devices/list``.

    The real payload marks batteries with ``deviceType: "BP"`` (plus a pseudo
    ``BP`` row per battery pack) and inverters with ``"INV"``/``"OG"``; the
    model prefix is the fallback for older firmware (verified live 2026-12-09).
    """
    device_type = (device.device_type or "").strip().upper()
    if device_type in BATTERY_DEVICE_TYPES:
        return False
    if device_type in INVERTER_DEVICE_TYPES:
        return True
    return (device.model or "").strip().upper().startswith(INVERTER_MODEL_PREFIXES)


def _select_open_api_device(records: list[OpenApiDevice]) -> OpenApiDevice | None:
    """Return the inverter of a plant that carries the diagnostics.

    Batteries are filtered out first: a real plant lists its battery packs next
    to the inverter with the same ``deviceRole`` (live 2026-12-09), so the role
    alone could never name the inverter.

    ``deviceRole``: 2 master, 1 slave, 0 stand-alone. A master wins; exactly one
    stand-alone is accepted; a lone device is taken even when its role is
    missing. Several stand-alone inverters without a master marker are an
    independent installation (not a parallel group) — the plant stays visible
    and the first serial number is used for the diagnostics, with a warning.
    """
    candidates = [device for device in records if _open_device_is_inverter(device)]
    if not candidates:
        # No inverter recognised: fall back to the non-battery records only, so a
        # battery pack is never offered as the plant's diagnostic device.
        candidates = [
            device
            for device in records
            if (device.device_type or "").strip().upper() not in BATTERY_DEVICE_TYPES
        ]
    if not candidates:
        return None
    masters = [device for device in candidates if device.role == DeviceRole.MASTER]
    if masters:
        return masters[0]
    standalone = [
        device for device in candidates if device.role == DeviceRole.STANDALONE
    ]
    if len(standalone) == 1:
        return standalone[0]
    if len(candidates) == 1:
        return candidates[0]
    if standalone:
        # No master, but several independent inverters (customer plant
        # "IVGM20KLP3G01#2": five stand-alone units, all role 0). Hiding the
        # whole plant would be worse than naming one device for the diagnostics.
        chosen = sorted(standalone, key=lambda device: device.device_sn)[0]
        _LOGGER.warning(
            "Plant has %s stand-alone inverters and no master marker; using %s "
            "for the diagnostics (others: %s)",
            len(standalone),
            chosen.device_sn,
            ", ".join(
                device.device_sn for device in standalone if device is not chosen
            ),
        )
        return chosen
    return None


def _plant_candidate(
    plant_id: str,
    plant_name: str | None,
    device: OpenApiDevice,
    records: Iterable[OpenApiDevice] = (),
) -> PlantCandidate:
    """Build the selection entry for one plant.

    ``device_count`` is the number of devices ``devices/list`` returned for the
    plant (inverters and battery packs), never a guessed size. ``is_parallel``
    is true when the list carries a slave or more than one inverter: the setup
    dialog names such a plant a master/slave system. Without records the
    candidate keeps the single device it was built from.
    """
    devices = list(records)
    inverters = [item for item in devices if _open_device_is_inverter(item)]
    has_slave = any(item.role is DeviceRole.SLAVE for item in devices)
    return PlantCandidate(
        plant_id=plant_id,
        plant_name=plant_name,
        device_sn=device.device_sn,
        device_model=device.model,
        device_count=len(devices) or 1,
        is_parallel=has_slave or len(inverters) > 1,
        devices=tuple(
            PlantDevice(
                device_sn=item.device_sn,
                model=item.model,
                role=item.role,
                device_type=item.device_type,
            )
            for item in devices
        ),
    )


def _round(value: float | None, digits: int = 1) -> float | None:
    """Round a measured value, preserving None and exact zero."""
    if value is None:
        return None
    return round(value, digits)


def _split_grid_power(
    value: float | None,
) -> tuple[float | None, float | None]:
    """Split a signed grid value (+ import) into import/export channels.

    The energy tracker consumes the channels, so they stay independent of the
    display sign convention. ``abs(min(...))`` avoids a negative zero for an
    idle grid connection.
    """
    if value is None:
        return None, None
    return _round(max(value, 0.0)), _round(abs(min(value, 0.0)))


def _apply_grid_sign(value: float | None, sign: str) -> float | None:
    """Apply the display sign convention to a grid value (+ import)."""
    if value is not None and sign == GRID_SIGN_POSITIVE_EXPORT:
        return -value
    return value


def _snapshot_from_open_api(
    power: DevicePower,
    basic: OpenApiDevice | None,
    setting: DeviceSetting,
    history: DeviceTemps | None,
    *,
    grid_power_sign: str,
    device_sn: str | None,
) -> FelicitySnapshot:
    """Build one live snapshot from the documented Open API records.

    Since 2026-12-08 the legacy endpoints are withdrawn (vendor: "Home
    Assistant can only use the API on this document"), so every value has a
    documented source:

    * ``devicePowerData`` — ``pvPower``, ``emsPower`` (positive = charging),
      ``gridPower`` with the ``ctPower`` replacement, ``meterPower`` (house
      load) and ``emsSoc``.
    * ``deviceDataHistory`` — ``workMode`` and ``deviceDataTime`` (device local
      time, vendor answer 2026-12-09), plus the two temperatures.
    * ``deviceDataBasic`` / ``deviceSetting`` — the diagnostics and the
      control read-back.

    A missing value stays ``None``: nothing is defaulted to ``0``.
    """
    grid = _round(resolve_grid_power(power))
    if grid is None:
        grid_import_power = grid_export_power = None
    else:
        # The physical channels keep the specification sign (positive = import),
        # independent of the display option.
        grid_import_power, grid_export_power = _split_grid_power(grid)
    return FelicitySnapshot(
        solar_power_w=_round(power.pv_power_w),
        battery_soc=_round(power.battery_soc),
        battery_power_w=_round(power.battery_power_w),
        grid_power_w=(
            None if grid is None else _round(_apply_grid_sign(grid, grid_power_sign))
        ),
        home_power_w=_round(power.load_power_w),
        grid_import_power_w=grid_import_power,
        grid_export_power_w=grid_export_power,
        last_reported=None if history is None else history.last_reported,
        work_mode=None if history is None else history.work_mode,
        device_sn=power.device_sn or device_sn,
        source="open_api",
        open_grid_power_w=grid,
        open_battery_soc=power.battery_soc,
        collector_sn=basic.collector_sn if basic is not None else None,
        device_status=basic.status if basic is not None else None,
        device_model=basic.model if basic is not None else None,
        firmware_version=basic.firmware_version if basic is not None else None,
        rated_power_kwp=basic.rated_power_kwp if basic is not None else None,
        operated_mode=setting.operated_mode,
        grid_auto_start_charge_soc=setting.grid_auto_start_charge_soc,
        grid_auto_exit_charge_soc=setting.grid_auto_exit_charge_soc,
        gen_auto_start_charge_soc=setting.gen_auto_start_charge_soc,
        gen_auto_exit_charge_soc=setting.gen_auto_exit_charge_soc,
        battery_max_charged_current=setting.battery_max_charged_current,
        battery_max_discharge_current=setting.battery_max_discharge_current,
    )


def _merge_plant_power(
    legacy: FelicitySnapshot,
    power: PlantPower,
    *,
    grid_power_sign: str = GRID_SIGN_POSITIVE_IMPORT,
) -> FelicitySnapshot:
    """Replace the power values of a snapshot with the plant aggregate.

    Only the covered live values are taken over (solar, battery, grid); a
    missing plant value keeps the legacy/device value, and a hard ``0`` never
    overrides a measured legacy grid value (the same rule as the device merge).
    """
    grid = power.grid_power_w
    if grid in (None, 0.0) and power.ct_power_w not in (None, 0.0):
        grid = power.ct_power_w
    use_legacy_grid = grid is None or (
        grid == 0.0 and legacy.grid_power_w not in (None, 0)
    )
    if use_legacy_grid:
        grid_power = legacy.grid_power_w
        grid_import = legacy.grid_import_power_w
        grid_export = legacy.grid_export_power_w
    else:
        grid_import, grid_export = _split_grid_power(grid)
        grid_power = _round(_apply_grid_sign(grid, grid_power_sign))
    return replace(
        legacy,
        solar_power_w=(
            power.pv_power_w if power.pv_power_w is not None else legacy.solar_power_w
        ),
        battery_power_w=(
            power.battery_power_w
            if power.battery_power_w is not None
            else legacy.battery_power_w
        ),
        grid_power_w=grid_power,
        grid_import_power_w=grid_import,
        grid_export_power_w=grid_export,
        home_power_w=(
            power.load_power_w
            if power.load_power_w is not None
            else legacy.home_power_w
        ),
        battery_soc=(
            power.battery_soc if power.battery_soc is not None else legacy.battery_soc
        ),
        open_grid_power_w=power.grid_power_w,
        open_battery_soc=power.battery_soc,
    )


# ---------------------------------------------------------------------------
# Real cloud client
# ---------------------------------------------------------------------------


class FelicityApiClient:
    """Read-only client for the Felicity Solar cloud."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        config: FelicityClientConfig,
        *,
        token_update_cb: Callable[[OAuth2Tokens], Awaitable[None] | None] | None = None,
        time_source: Callable[[], float] = time.time,
    ) -> None:
        self._session = session
        self._config = config
        self._token_update_cb = token_update_cb
        self._time_source = time_source
        self._tokens = OAuth2Tokens(
            access_token=config.access_token or "",
            refresh_token=config.refresh_token,
            expires_at=config.token_expires_at,
        )
        self._plant_id: str | None = config.plant_id
        self._resolved_device_sn: str | None = config.device_sn
        # Endpoints whose token the Open API rejected. A permission rejection
        # is a property of the account, not of the token: it stays for the
        # whole client session (a reauth creates a new client and retries).
        self._open_api_denied: set[_OpenApiEndpoint] = set()
        # One client serves every plant subentry, so the coordinator polls run
        # concurrently: a token refresh must not race another poll.
        self._token_lock = asyncio.Lock()
        # Plant time zone (from devices/list) so ``dateStr`` and the record
        # timestamps use the hardware's local time, not the server's.
        self._plant_time_zones: dict[str, tzinfo | None] = {}

    @property
    def resolved_device_sn(self) -> str | None:
        """Return the serial number that was actually used."""
        return self._resolved_device_sn

    async def async_get_snapshot(
        self,
        *,
        device_sn: str | None = None,
        plant_id: str | None = None,
    ) -> FelicitySnapshot:
        """Fetch and normalise one live snapshot from the documented Open API.

        ``device_sn``/``plant_id`` override the entry configuration: one client
        serves every plant of the account, so the plant is passed per poll.

        ``devicePowerData`` is the mandatory source — without it there is no
        live value at all. Diagnostics, settings, history and warnings degrade
        to "unknown" when the account is not enabled for them, so a partially
        enabled account still shows the live values instead of failing every
        poll.
        """
        target_sn = _clean_text(device_sn) or _clean_text(self._config.device_sn)
        if not target_sn:
            raise FelicityNoDataError("Felicity Cloud did not resolve a device serial")
        self._resolved_device_sn = target_sn
        target_plant = plant_id or self._config.plant_id

        power = await self._async_open_api_call(
            "devicePowerData", lambda: self.async_get_device_power(target_sn)
        )
        if power is None:
            # The account is not enabled for /openApi/** (code 998). Without it
            # there is no data source left, but a reauth would only loop: the
            # token itself is fine. Report "no data" once per poll instead.
            raise FelicityOpenApiDisabledError(
                "The Felicity account is not enabled for the Open API"
            )
        basic = await self._async_open_api_call(
            "deviceDataBasic", lambda: self.async_get_device_basic(target_sn)
        )
        setting = await self._async_open_api_call(
            "deviceSetting", lambda: self.async_get_device_setting(target_sn)
        )
        history = await self._async_open_api_call(
            "deviceHistory",
            lambda: self.async_get_device_temperature(target_sn, plant_id=target_plant),
        )
        warns = await self._async_open_api_call(
            "deviceWarn", lambda: self.async_get_device_warns(target_sn)
        )

        snapshot = _snapshot_from_open_api(
            power,
            basic,
            setting if setting is not None else DeviceSetting(device_sn=target_sn),
            history,
            grid_power_sign=self._config.grid_power_sign,
            device_sn=target_sn,
        )
        if not snapshot.has_any_value:
            raw_keys = (
                sorted(str(key) for key in power.raw)
                if isinstance(power.raw, Mapping)
                else []
            )
            _LOGGER.debug(
                "devicePowerData returned no usable live values (record keys: %s)",
                ", ".join(raw_keys[:20]) or "none",
            )
            raise FelicityNoDataError(
                "Felicity Cloud responded, but none of the requested values "
                "were present"
            )
        return replace(
            snapshot,
            warnings=tuple(warns or ()),
            warnings_available=warns is not None,
            heat_sink_temp_c=None if history is None else history.heat_sink_c,
            ambient_temp_c=None if history is None else history.ambient_c,
        )

    async def _async_open_api_call(
        self, endpoint: _OpenApiEndpoint, call: Callable[[], Awaitable[Any]]
    ) -> Any:
        """Run one Open API call, degrading only on an access rejection.

        Token handling happens *before* the guard: an expired token or a failed
        refresh is a real authentication problem and must reach the
        coordinator/reauth flow, not be mistaken for a missing Open API
        permission. The denial is remembered for the whole client session; a
        token refresh does not re-enable the endpoint, only a reauth (new
        client) does.
        """
        await self._async_ensure_token()
        if endpoint in self._open_api_denied:
            return None
        try:
            return await call()
        except FelicityOpenApiAccessError as err:
            self._open_api_denied.add(endpoint)
            _LOGGER.warning(
                "Felicity Open API rejected the token for %s (%s); this account "
                "is not enabled for that endpoint. It stays unavailable for this "
                "session (a reauth retries), the other values keep updating. "
                "See docs/OPEN_API_QUESTIONS.md.",
                endpoint,
                err,
            )
            return None

    # -- HTTP / auth ---------------------------------------------------------

    def _auth_header(self) -> str:
        """Return a Felicity-compatible Authorization header."""
        token = self._tokens.access_token
        if not token:
            raise FelicityAuthError("No Felicity Cloud access token configured")
        if token.startswith(("Bearer ", "Bearer_")):
            return token
        return f"Bearer_{token}"

    async def async_open_api_request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        json_body: Mapping[str, Any] | None = None,
        timeout: float | None = None,
    ) -> Any:
        """Call an ``/openApi/...`` endpoint.

        All ``/openApi/**`` endpoints (login, refresh and data) live on the
        node's ``open-api`` host and expect ``Authorization: Bearer_<token>``.
        The token from ``/openApi/sec/login`` is only valid for paths starting
        with ``openApi``.
        """
        await self._async_ensure_token()
        url = urljoin(f"{self._config.open_api_data_base_url}/", path.lstrip("/"))
        headers = {
            "Accept": "application/json",
            "Authorization": self._auth_header(),
            # Required by the vendor documentation for /openApi/** calls.
            "Lang": "en_US",
            # Identification header the vendor asked for; some accounts only
            # enable the Open API when it is present.
            "X-User-Permission": "HomeAssistant",
            # Node of the account; the cloud refuses accounts from a client
            # without it since the node rollout (code 1006062).
            "Node": self._config.node,
        }
        if json_body is not None:
            headers["Content-Type"] = "application/json"

        def _log_failure(status: int | None = None, text: str | None = None) -> None:
            _log_open_api_failure(
                method=method,
                url=url,
                headers=headers,
                params=params,
                json_body=json_body,
                status=status,
                text=text,
            )

        try:
            async with self._session.request(
                method,
                url,
                json=json_body,
                params=params,
                headers=headers,
                timeout=aiohttp.ClientTimeout(
                    total=timeout if timeout is not None else DEFAULT_TIMEOUT
                ),
            ) as response:
                text = await response.text()
                status = response.status
        except TimeoutError as err:
            raise FelicityConnectionError(
                "Timeout while contacting the Felicity Open API"
            ) from err
        except aiohttp.ClientError as err:
            raise FelicityConnectionError(
                f"Could not reach the Felicity Open API: {err}"
            ) from err

        if status in (401, 403):
            # A rejection of the /openApi/** token. Expiry is handled by the
            # proactive refresh (a failed refresh raises FelicityAuthError →
            # reauth); here it means the account is not enabled for this
            # endpoint, which degrades instead of looping through reauth.
            _log_failure(status, text)
            raise FelicityOpenApiAccessError(
                f"Felicity Open API rejected the token (HTTP {status})"
            )
        if status == 429:
            _log_failure(status, text)
            raise FelicityApiError("Felicity Open API rate limit reached")
        if status >= 500:
            _log_failure(status, text)
            raise FelicityConnectionError(
                f"Felicity Open API server error (HTTP {status})"
            )
        if status >= 400:
            _log_failure(status, text)
            raise FelicityApiError(
                f"Felicity Open API returned HTTP {status}: {text[:160]}"
            )

        try:
            payload = json.loads(text)
        except json.JSONDecodeError as err:
            _log_failure(status, text)
            raise FelicityApiError(
                "Felicity Open API returned a non-JSON response"
            ) from err
        # Only "not authenticated" (998) means the account has no Open API
        # access; expired/revoked token codes (4010000, 1000004, 1000005, ...)
        # are real auth failures and must keep propagating to the reauth flow.
        if isinstance(payload, Mapping) and str(payload.get("code")) == "998":
            _log_failure(status, text)
            raise FelicityOpenApiAccessError(
                "Felicity Open API rejected the token (code 998)"
            )
        try:
            return _unwrap_envelope(payload)
        except FelicityError:
            _log_failure(status, text)
            raise

    # -- Open API: plants and devices ---------------------------------------

    # -- API calls -----------------------------------------------------------

    async def async_get_plant_snapshot(
        self, plant_id: str, device_sn: str | None
    ) -> FelicitySnapshot:
        """Fetch one plant: aggregate power when available, device diagnostics.

        The customer confirmed that ``plantPowerData`` is already aggregated for
        master/slave plants (2026-11-11), so HA must not add device readings on
        top. The per-device snapshot still supplies the diagnostics and the
        legacy fields (``work_mode``, ``last_reported``, SOC fallback).
        """
        snapshot = await self.async_get_snapshot(device_sn=device_sn, plant_id=plant_id)
        power = await self._async_open_api_call(
            "plantPowerData", lambda: self.async_get_plant_power(plant_id)
        )
        if power is None:
            return snapshot
        return _merge_plant_power(
            snapshot, power, grid_power_sign=self._config.grid_power_sign
        )

    async def async_list_plants_for_selection(self) -> list[PlantCandidate]:
        """Return the plants the user may connect, one candidate per plant.

        Only the documented Open API is used: ``plants/list`` plus
        ``devices/list`` per plant, whose ``deviceRole`` names the master. A
        plant whose device cannot be determined is not offered — a plant entry
        needs one device for the diagnostics.

        A rejected ``/openApi/**`` token is *not* swallowed here: without the
        Open API there is no data source left, so the config flow has to say so
        instead of claiming the account had no plants.
        """
        plants = await self.async_get_plants()
        candidates: list[PlantCandidate] = []
        for plant in plants:
            records = await self.async_get_plant_devices(plant.plant_id)
            device = _select_open_api_device(records)
            if device is None:
                _LOGGER.debug(
                    "Plant %s has no identifiable master or stand-alone device; "
                    "not offered",
                    plant.plant_id,
                )
                continue
            candidates.append(
                _plant_candidate(plant.plant_id, plant.name, device, records)
            )
        return sorted(
            candidates, key=lambda item: (item.plant_name or "", item.plant_id)
        )

    async def async_get_plants(self) -> list[Plant]:
        """Return every plant of the account."""
        # The endpoint requires pagination (2002006 without it, verified live).
        payload = await self.async_open_api_request(
            "GET", API_OPEN_PLANTS, params={"pageNum": "1", "pageSize": "100"}
        )
        return parse_plants(payload)

    async def async_get_plant_power(self, plant_id: str) -> PlantPower:
        """Return the real-time values of one plant."""
        path = API_OPEN_PLANT_POWER.format(plant_id=quote(plant_id, safe=""))
        payload = await self.async_open_api_request("GET", path)
        return parse_plant_power(payload, plant_id)

    async def async_get_plant_energy(
        self,
        plant_id: str,
        *,
        period: str = "day",
        date_str: str | None = None,
    ) -> PlantEnergy:
        """Return the energy counters of one plant for one period."""
        params: dict[str, Any] = {"plantId": plant_id, "type": period}
        if date_str:
            params["dateStr"] = date_str
        payload = await self.async_open_api_request(
            "GET", API_OPEN_PLANT_ENERGY, params=params
        )
        return parse_plant_energy(payload, plant_id)

    async def async_get_plant_devices(self, plant_id: str) -> list[OpenApiDevice]:
        """Return the inverters and batteries of one plant."""
        payload = await self.async_open_api_request(
            "GET",
            API_OPEN_DEVICES,
            params={"plantId": plant_id, "pageNum": "1", "pageSize": "100"},
        )
        return parse_devices(payload)

    async def async_get_device_basic(self, device_sn: str) -> OpenApiDevice | None:
        """Return the basic information of one device."""
        path = API_OPEN_DEVICE_BASIC.format(device_sn=quote(device_sn, safe=""))
        payload = await self.async_open_api_request("GET", path)
        return parse_device_basic(payload)

    async def async_get_device_power(self, device_sn: str) -> DevicePower:
        """Return the real-time power values of one device."""
        path = API_OPEN_DEVICE_POWER.format(device_sn=quote(device_sn, safe=""))
        payload = await self.async_open_api_request("GET", path)
        return parse_device_power(payload, device_sn)

    async def async_get_device_setting(self, device_sn: str) -> DeviceSetting:
        """Return the current remote-control settings of one device (read)."""
        path = API_OPEN_DEVICE_SETTING_READ.format(device_sn=quote(device_sn, safe=""))
        payload = await self.async_open_api_request("GET", path)
        return parse_device_setting(payload, device_sn)

    async def async_write_device_setting(
        self, device_sn: str, content: Mapping[str, Any]
    ) -> None:
        """Write changed remote-control settings of one device.

        Customer rules of 2026-11-13: send only the changed fields under
        ``content``, expect no result, read back after 30 s. The master guard,
        the rate limit and the range check live in ``controls.py``; this
        method performs the documented POST and nothing else.
        """
        await self.async_open_api_request(
            "POST",
            API_OPEN_DEVICE_SETTING,
            json_body={"deviceSn": device_sn, "content": dict(content)},
        )

    async def async_get_device_role(
        self, plant_id: str, device_sn: str
    ) -> DeviceRole | None:
        """Return the ``deviceRole`` of one device, or None when unknown.

        A missing role must never be read as "writable" — the caller refuses
        the write instead (customer rule of 2026-11-13).
        """
        target = device_sn.strip().upper()
        for device in await self.async_get_plant_devices(plant_id):
            if (device.device_sn or "").strip().upper() == target:
                return device.role
        return None

    async def async_get_device_setting_params(
        self, type_code: str, sub_type_code: str
    ) -> SettingParams:
        """Return the model-dependent ranges and labels of the settings."""
        payload = await self.async_open_api_request(
            "GET",
            API_OPEN_DEVICE_SETTING_PARAMS,
            params={"typeCode": type_code, "subTypeCode": sub_type_code},
        )
        return parse_setting_params(payload)

    async def async_get_device_type_codes(
        self, plant_id: str, device_sn: str
    ) -> tuple[str | None, str | None]:
        """Return the numeric ``typeCode``/``subTypeCode`` of one device.

        ``deviceDataBasic`` only carries the family word (``type: "INV"``);
        the params endpoint needs the numeric code from ``devices/list``
        (verified live on 2026-11-13: ``82``/``12898``).
        """
        target = device_sn.strip().upper()
        for device in await self.async_get_plant_devices(plant_id):
            if (device.device_sn or "").strip().upper() == target:
                return device.type_code, device.sub_type_code
        return None, None

    async def async_get_device_warns(self, device_sn: str) -> list[DeviceWarn]:
        """Return the open alarms and faults of one device."""
        path = API_OPEN_DEVICE_WARN.format(device_sn=quote(device_sn, safe=""))
        payload = await self.async_open_api_request("GET", path, params={"state": "0"})
        return parse_device_warns(payload)

    async def async_get_device_temperature(
        self, device_sn: str, *, plant_id: str | None = None
    ) -> DeviceTemps | None:
        """Return the temperatures of the newest history record of a device.

        The endpoint sorts newest first (verified live on 2026-11-16 and
        confirmed by the customer), so ``pageSize=1`` returns exactly the
        record this integration needs. Asking for 300 records of a whole day
        took ~9 s because of the 100+ fields per record; the single record
        answers in ~0.2 s.

        ``dateStr`` and the record timestamps are in the plant's local time
        (customer, 2026-11-20). The zone comes from ``devices/list`` and is
        cached per plant; without it the server clock is used instead of
        guessing an offset.
        """
        tz = self.plant_time_zone(plant_id)
        now = datetime.now(tz) if tz is not None else datetime.now()
        path = API_OPEN_DEVICE_HISTORY.format(device_sn=quote(device_sn, safe=""))
        params = {
            "dateStr": now.strftime("%Y-%m-%d %H:%M:%S"),
            "pageNum": "1",
            "pageSize": "1",
        }
        payload = await self.async_open_api_request("GET", path, params=params)
        records = history_records(payload)
        return parse_device_history(records if records else None, tz=tz)

    def plant_time_zone(self, plant_id: str | None) -> tzinfo | None:
        """Return the cached plant time zone, if ``devices/list`` named one."""
        if not plant_id:
            return None
        return self._plant_time_zones.get(plant_id)

    async def async_prime_plant_time_zone(self, plant_id: str) -> tzinfo | None:
        """Read the plant time zone once and cache it.

        ``devices/list`` carries ``timeZone`` (``UTC+08:00``); the history call
        needs it to build ``dateStr`` in the hardware's local time. Called at
        setup so the poll path never spends a request on it. A plant without a
        readable zone stays on the server clock instead of guessing.
        """
        if plant_id in self._plant_time_zones:
            return self._plant_time_zones[plant_id]
        tz: tzinfo | None = None
        try:
            devices = await self.async_get_plant_devices(plant_id)
        except FelicityError as err:
            _LOGGER.debug("No plant time zone for %s: %s", plant_id, err)
            devices = []
        for device in devices:
            tz = _parse_utc_offset(device.time_zone)
            if tz is not None:
                break
        self._plant_time_zones[plant_id] = tz
        return tz

    async def async_get_plant_totals(self, plant_id: str) -> PlantTotals | None:
        """Return the summed live values of every inverter of one plant.

        The plant page needs the whole plant, while the device entities stay
        per inverter (customer, 2026-11-20/23). One request per inverter; a
        single failed device is skipped instead of failing the whole sum.
        """
        devices = await self.async_get_plant_devices(plant_id)
        inverters = [
            device
            for device in devices
            if (device.device_type or "").upper() == "INV"
            or (device.device_type or "").upper() in INVERTER_DEVICE_TYPES
        ]
        if not inverters:
            return None
        results = await asyncio.gather(
            *(self.async_get_device_power(device.device_sn) for device in inverters),
            return_exceptions=True,
        )
        powers = [result for result in results if isinstance(result, DevicePower)]
        if not powers:
            return None
        master_sn = next(
            (
                device.device_sn
                for device in inverters
                if device.role == DeviceRole.MASTER
            ),
            None,
        )
        return combine_plant_powers(powers, master_sn=master_sn)

    async def async_get_plant_day_energy(self, plant_id: str) -> DeviceEnergy | None:
        """Return today's plant-wide energy counters (all inverters).

        The portal chart is plant-wide: for a 12-inverter plant the plant record
        reported 87.5 kWh of PV where the master device alone had 46.1 kWh
        (verified live 2026-12-14). The plant subentry therefore reads this
        record, not the per-device one.
        """
        tz = self.plant_time_zone(plant_id)
        now = datetime.now(tz) if tz is not None else datetime.now()
        params = {
            "plantId": plant_id,
            "timeDimension": "day",
            "dateStr": f"{now.strftime('%Y-%m-%d')} 00:00:00",
            "pageNum": "1",
            "pageSize": "1",
        }
        payload = await self.async_open_api_request(
            "GET", API_OPEN_PLANT_ENERGY, params=params
        )
        return parse_plant_day_energy(payload)

    async def async_get_device_energy(
        self, device_sn: str, *, plant_id: str | None = None
    ) -> DeviceEnergy | None:
        """Return today's cumulative energy of one device (customer mapping).

        ``dateStr`` is the day in the plant's local time; the record carries
        the running totals of that day, not deltas (customer, 2026-11-20).
        """
        tz = self.plant_time_zone(plant_id)
        now = datetime.now(tz) if tz is not None else datetime.now()
        params = {
            "deviceSn": device_sn,
            "dateStr": f"{now.strftime('%Y-%m-%d')} 00:00:00",
            "pageNum": "1",
            "pageSize": "1",
            "queryType": "1",
            "timeDimension": "day",
        }
        payload = await self.async_open_api_request(
            "GET", API_OPEN_DEVICE_ENERGY, params=params
        )
        return parse_device_energy(payload)

    async def _async_ensure_token(self) -> str:
        """Return a usable access token, refreshing proactively if needed."""
        if self._tokens.access_token and not self._token_is_expiring():
            return self._tokens.access_token
        async with self._token_lock:
            # Another poll may have refreshed the token while we waited.
            if self._tokens.access_token and not self._token_is_expiring():
                return self._tokens.access_token
            if self._tokens.refresh_token:
                # Also covers entries that only stored a refresh token.
                await self._async_refresh_access_token()
                return self._tokens.access_token
            if self._tokens.access_token:
                # No refresh token available: use the existing token and let the
                # API reject it (401 → FelicityAuthError → reauth).
                return self._tokens.access_token
            raise FelicityAuthError("No Felicity Cloud access token configured")

    def _token_is_expiring(self) -> bool:
        expires_at = self._tokens.expires_at
        return bool(
            expires_at is not None
            and expires_at - TOKEN_REFRESH_MARGIN <= self._time_source()
        )

    async def _async_refresh_access_token(self) -> None:
        """Call POST /openApi/sec/refreshToken and persist the new token pair."""
        refresh_token = self._tokens.refresh_token
        if not refresh_token:
            raise FelicityAuthError("No refresh token available")

        # Login and refresh run on the node's open-api host (vendor doc).
        url = urljoin(
            f"{self._config.open_api_base_url.rstrip('/')}/",
            API_OPEN_REFRESH_TOKEN.lstrip("/"),
        )
        try:
            async with self._session.post(
                url,
                json={"refreshToken": refresh_token},
                headers={
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                    "Lang": "en_US",
                    "X-User-Permission": "HomeAssistant",
                    # Same node as the login; without it the cloud may refuse the
                    # refresh as an outdated client (code 1006062).
                    "Node": self._config.node,
                },
                timeout=aiohttp.ClientTimeout(total=DEFAULT_TIMEOUT),
            ) as response:
                status = response.status
                text = await response.text()
        except TimeoutError as err:
            raise FelicityConnectionError(
                "Timeout contacting Felicity token refresh endpoint"
            ) from err
        except aiohttp.ClientError as err:
            raise FelicityConnectionError(
                f"Could not reach Felicity token refresh endpoint: {err}"
            ) from err

        if status in (401, 403):
            raise FelicityAuthError(
                "Felicity refresh token rejected — re-authentication required"
            )
        if status == 429:
            raise FelicityApiError("Felicity token refresh rate limit reached")
        if status >= 500:
            raise FelicityConnectionError(
                f"Felicity token refresh endpoint error (HTTP {status})"
            )
        if status >= 400:
            raise FelicityApiError(f"Felicity token refresh failed (HTTP {status})")

        try:
            body = json.loads(text)
        except json.JSONDecodeError as err:
            _LOGGER.debug("Token refresh returned non-JSON (HTTP %s)", status)
            raise FelicityApiError(
                "Felicity token refresh returned a non-JSON response"
            ) from err

        if not isinstance(body, dict):
            raise FelicityApiError("Unexpected token refresh response format")

        data = body.get("data") or {}
        if not isinstance(data, dict):
            raise FelicityAuthError("Felicity token refresh response missing data")

        new_access = _clean_text(data.get("token"))
        if not new_access:
            raise FelicityAuthError("Felicity token refresh did not return a new token")

        new_refresh = _clean_text(data.get("refreshToken")) or refresh_token
        new_expires = _to_epoch_seconds(data.get("tokenExpireTime"))

        self._tokens = OAuth2Tokens(
            access_token=new_access,
            refresh_token=new_refresh,
            expires_at=new_expires,
        )

        if self._token_update_cb is not None:
            result = self._token_update_cb(self._tokens)
            if result is not None:
                await result


# ---------------------------------------------------------------------------
# Demo client
# ---------------------------------------------------------------------------


class DemoFelicityApiClient:
    """Deterministic, self-contained simulator for local development.

    The simulation integrates the battery SOC over time and derives a
    physically consistent power flow.  It is only used when demo mode is
    selected or when no credentials at all are configured.  It is never a
    fallback for a broken real connection.
    """

    def __init__(
        self,
        *,
        time_source: Callable[[], datetime] | None = None,
        grid_power_sign: str = GRID_SIGN_POSITIVE_IMPORT,
    ) -> None:
        self._time_source = time_source or (lambda: datetime.now().astimezone())
        self._grid_power_sign = grid_power_sign
        self._last_at: datetime | None = None
        self._soc = 64.0
        self._capacity_kwh = 5.12
        self._resolved_device_sn = "DEMO-FELICITY-0001"
        # Open API records simulated alongside the snapshot so the hybrid
        # getters and the snapshot always show the same values.
        self._last_power: DevicePower | None = None
        self._last_basic: OpenApiDevice | None = None
        self._last_setting: DeviceSetting | None = None
        # Writes accepted by the demo survive the next simulation step, so the
        # 30 s read-back shows the new value like a real device does.
        self._setting_overrides: dict[str, Any] = {}

    @property
    def resolved_device_sn(self) -> str | None:
        return self._resolved_device_sn

    async def async_get_plant_snapshot(
        self, plant_id: str, device_sn: str | None = None
    ) -> FelicitySnapshot:
        """Return the simulated snapshot of one plant."""
        return await self.async_get_snapshot()

    async def async_get_snapshot(
        self, *, device_sn: str | None = None, plant_id: str | None = None
    ) -> FelicitySnapshot:
        """Return a simulated but plausible live snapshot (one inverter)."""
        now = self._time_source()
        hour = now.hour + now.minute / 60 + now.second / 3600

        daylight = max(0.0, math.sin(math.pi * (hour - 6.0) / 12.0))
        cloud_factor = 0.84 + 0.16 * math.sin(now.timestamp() / 1800.0)
        solar = 5400.0 * (daylight**1.25) * cloud_factor

        load = (
            280.0
            + 650.0 * math.exp(-(((hour - 7.2) / 1.2) ** 2))
            + 900.0 * math.exp(-(((hour - 19.0) / 2.2) ** 2))
            + 350.0 * daylight
        )

        elapsed_hours = 1 / 60
        if self._last_at is not None:
            elapsed_hours = max(
                0.0, min((now - self._last_at).total_seconds() / 3600.0, 0.5)
            )
        self._last_at = now

        surplus = solar - load
        battery_power = 0.0
        if surplus > 50.0 and self._soc < 100.0:
            battery_power = min(surplus, 3000.0)
        elif surplus < -50.0 and self._soc > 20.0:
            battery_power = max(surplus, -3000.0)

        # Limit the simulated power by remaining/available energy so the SOC
        # cannot jump beyond its physical bounds between two polls.
        if battery_power > 0:
            max_charge = (100.0 - self._soc) / 100.0 * self._capacity_kwh * 1000.0
            if elapsed_hours > 0:
                max_charge = max_charge / elapsed_hours
            battery_power = min(battery_power, max_charge)
        elif battery_power < 0:
            max_discharge = (self._soc - 20.0) / 100.0 * self._capacity_kwh * 1000.0
            if elapsed_hours > 0:
                max_discharge = max_discharge / elapsed_hours
            battery_power = max(battery_power, -max_discharge)

        self._soc = max(
            20.0,
            min(
                100.0,
                self._soc
                + (battery_power * elapsed_hours / 1000.0) / self._capacity_kwh * 100.0,
            ),
        )

        grid_power = load - solar + battery_power
        if self._soc >= 99.9 and solar > load:
            # Battery full: the surplus is exported instead of charging.
            grid_power = load - solar

        # Simulated Open API records: one source for the snapshot fields and
        # for async_get_device_power/basic/setting (PR environment is demo).
        self._last_power = DevicePower(
            device_sn=self._resolved_device_sn,
            pv_power_w=round(solar, 1),
            battery_soc=round(self._soc, 1),
            battery_power_w=round(battery_power, 1),
            grid_power_w=round(grid_power, 1),
            load_power_w=round(load, 1),
        )
        self._last_basic = OpenApiDevice(
            device_sn=self._resolved_device_sn,
            model="IVGM20KLP3G1 (Demo)",
            firmware_version="0.7.4-demo",
            rated_power_kwp=10.0,
            type_code="HYBRID",
            sub_type_code="HYBRID-DEMO",
            online=True,
            collector_sn="DEMO-COLLECTOR-001",
            status=DEVICE_STATUS_NORMAL,
        )
        self._last_setting = parse_device_setting(
            {
                "data": {
                    "deviceSn": self._resolved_device_sn,
                    "operatedMode": 2,  # Zero Export To CT, matches demo work mode
                    "gridAutoStartChargeSoc": 20.0,
                    "gridAutoExitChargeSoc": 80.0,
                    "genAutoStartChargeSoc": 30.0,
                    "genAutoExitChargeSoc": 90.0,
                    "batteryMaxChargedCurrent": 50.0,
                    "batteryMaxDischargeCurrent": 50.0,
                    **self._setting_overrides,
                }
            },
            self._resolved_device_sn,
        )

        grid_import, grid_export = _split_grid_power(grid_power)

        return FelicitySnapshot(
            solar_power_w=round(solar, 1),
            battery_soc=round(self._soc, 1),
            battery_power_w=round(battery_power, 1),
            # The simulation produces + import; the display option behaves
            # exactly like in the cloud path (same helpers).
            grid_power_w=_round(_apply_grid_sign(grid_power, self._grid_power_sign)),
            # ``meterPower`` is the home load; the simulation uses the same
            # source so the demo shows the sensor like a real device does.
            home_power_w=round(load, 1),
            grid_import_power_w=grid_import,
            grid_export_power_w=grid_export,
            last_reported=now,
            work_mode="Zero Export To CT (Demo)",
            device_sn=self._resolved_device_sn,
            source="demo",
            collector_sn=self._last_basic.collector_sn,
            device_status=self._last_basic.status,
            device_model=self._last_basic.model,
            firmware_version=self._last_basic.firmware_version,
            rated_power_kwp=self._last_basic.rated_power_kwp,
            operated_mode=self._last_setting.operated_mode,
            grid_auto_start_charge_soc=self._last_setting.grid_auto_start_charge_soc,
            grid_auto_exit_charge_soc=self._last_setting.grid_auto_exit_charge_soc,
            gen_auto_start_charge_soc=self._last_setting.gen_auto_start_charge_soc,
            gen_auto_exit_charge_soc=self._last_setting.gen_auto_exit_charge_soc,
            battery_max_charged_current=self._last_setting.battery_max_charged_current,
            battery_max_discharge_current=self._last_setting.battery_max_discharge_current,
            open_grid_power_w=self._last_power.grid_power_w,
            open_battery_soc=self._last_power.battery_soc,
            # Demo: the event endpoint is considered reachable and empty, so
            # the problem sensor shows "ok" instead of "unknown".
            warnings_available=True,
            heat_sink_temp_c=41.2,
            ambient_temp_c=27.8,
        )

    async def _async_demo_records(
        self,
    ) -> tuple[DevicePower, OpenApiDevice, DeviceSetting]:
        """Return the simulated Open API records, running one simulation if needed."""
        if (
            self._last_power is None
            or self._last_basic is None
            or self._last_setting is None
        ):
            await self.async_get_snapshot()
        power = self._last_power
        basic = self._last_basic
        setting = self._last_setting
        if power is None or basic is None or setting is None:
            raise FelicityNoDataError("Demo simulation produced no Open API records")
        return power, basic, setting

    async def async_get_plant_totals(self, plant_id: str) -> PlantTotals | None:
        """The demo has one simulated inverter, which is the plant."""
        snapshot = await self.async_get_snapshot()
        return PlantTotals(
            solar_power_w=snapshot.solar_power_w,
            grid_power_w=snapshot.grid_power_w,
            battery_power_w=snapshot.battery_power_w,
            home_power_w=snapshot.home_power_w,
            battery_soc=snapshot.battery_soc,
        )

    async def async_get_device_power(self, device_sn: str) -> DevicePower:
        """Return the simulated devicePowerData values (demo / PR environment)."""
        power, _, _ = await self._async_demo_records()
        return power

    async def async_get_device_energy(
        self, device_sn: str, *, plant_id: str | None = None
    ) -> DeviceEnergy | None:
        """The demo has no day-counter record; the coordinator integrates power.

        ``None`` (not zeroes) keeps the demo on the same path as a real account
        without Open API access: no day totals are invented, the cumulative
        sensors come from integrating the simulated live power.
        """
        return None

    async def async_get_device_basic(self, device_sn: str) -> OpenApiDevice | None:
        """Return the simulated deviceDataBasic record (demo / PR environment)."""
        _, basic, _ = await self._async_demo_records()
        return basic

    async def async_get_device_setting(self, device_sn: str) -> DeviceSetting:
        """Return the simulated deviceSetting record (demo / PR environment)."""
        _, _, setting = await self._async_demo_records()
        return setting

    async def async_write_device_setting(
        self, device_sn: str, content: Mapping[str, Any]
    ) -> None:
        """Accept a simulated write and keep it for the next read-back."""
        known = {
            "operatedMode",
            "gridAutoStartChargeSoc",
            "gridAutoExitChargeSoc",
            "genAutoStartChargeSoc",
            "genAutoExitChargeSoc",
            "batteryMaxChargedCurrent",
            "batteryMaxDischargeCurrent",
        }
        accepted = {key: value for key, value in content.items() if key in known}
        if not accepted:
            return
        self._setting_overrides.update(accepted)
        # Refresh the cached record so a read before the next simulation step
        # already shows the written values.
        await self.async_get_snapshot()

    async def async_get_device_role(
        self, plant_id: str, device_sn: str
    ) -> DeviceRole | None:
        """The demo device is a stand-alone unit and therefore writable."""
        return DeviceRole.STANDALONE

    async def async_get_device_setting_params(
        self, type_code: str, sub_type_code: str
    ) -> SettingParams:
        """The demo has no model-specific ranges; the documented ones apply."""
        return SettingParams()

    async def async_get_device_type_codes(
        self, plant_id: str, device_sn: str
    ) -> tuple[str | None, str | None]:
        """Demo values matching the T-REX/IVGM family."""
        return "82", "12898"


# ---------------------------------------------------------------------------
# Login helpers
# ---------------------------------------------------------------------------

# RSA public key provided by Felicity Solar for password encryption.
# Source: Open API documentation, section "login".
_FELICITY_RSA_PUBKEY_B64: Final = (
    "MFwwDQYJKoZIhvcNAQEBBQADSwAwSAJBAK0GDivaRzIKeTmQnAxAYh2LChuHWDp0"
    "yHZ0zIvm+Eoi7J+rx7phqR7EtkBDO3HWqAXVkNDeeQaU32P5w1Q4FVUCAwEAAQ=="
)


@dataclass
class LoginResult:
    """Tokens returned by /openApi/sec/login or /openApi/sec/refreshToken."""

    access_token: str
    # None when the cloud did not report an expiry; the client then never
    # schedules a proactive refresh and relies on the 401 path.
    token_expires_at: int | None
    refresh_token: str
    ref_token_expires_at: int | None


def _rsa_encrypt_password(plaintext: str) -> str:
    """Encrypt *plaintext* with Felicity's RSA public key (PKCS#1 v1.5).

    Returns the ciphertext as a Base64 string, matching the Java example in
    the Open API docs (``Cipher.getInstance("RSA")`` = PKCS#1 v1.5).
    """
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    key_bytes = base64.b64decode(_FELICITY_RSA_PUBKEY_B64)
    public_key = serialization.load_der_public_key(key_bytes)
    ciphertext = public_key.encrypt(plaintext.encode(), padding.PKCS1v15())
    return base64.b64encode(ciphertext).decode()


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------


async def async_login(
    session: aiohttp.ClientSession,
    username: str,
    password: str,
    *,
    open_api_base_url: str = OPEN_API_BASE_URL,
    node: str = "INT",
) -> LoginResult:
    """Log in with ``POST /openApi/sec/login`` and return the token pair.

    The password is RSA-encrypted with Felicity's public key before it leaves
    the process (the Java example in the vendor documentation uses the same
    PKCS#1 v1.5 scheme). It is never stored or logged.

    Felicity withdrew ``POST /userlogin`` on 2026-12-08 ("due to interface
    security concerns … roll back to the initial version"); this is the
    original, single-step flow again. The ``Node`` header stays on the request:
    the current web client sends it on every call, and a client without it is
    refused for existing accounts (code 1006062, customer report 2026-12-07).

    Raises FelicityAuthError for bad credentials, FelicityConnectionError for
    network problems, FelicityClientUpgradeRequired for the client-generation
    refusal and FelicityApiError for any other unexpected response.
    """
    encrypted_pw = _rsa_encrypt_password(password)
    # The ciphertext is a secret too: redact it if the cloud echoes it back.
    secrets = (username, password, encrypted_pw)
    url = urljoin(f"{open_api_base_url.rstrip('/')}/", API_OPEN_LOGIN.lstrip("/"))
    try:
        async with session.post(
            url,
            json={"userName": username, "password": encrypted_pw},
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
                # Required by the vendor documentation for /openApi/** calls.
                "Lang": "en_US",
                "Node": node,
                # Identification header the vendor asked for; some accounts only
                # enable the Open API when it is present.
                "X-User-Permission": "HomeAssistant",
            },
            timeout=aiohttp.ClientTimeout(total=DEFAULT_TIMEOUT),
        ) as response:
            status = response.status
            text = await response.text()
    except TimeoutError as err:
        raise FelicityConnectionError("Timeout contacting Felicity Open API") from err
    except aiohttp.ClientError as err:
        raise FelicityConnectionError(
            f"Could not reach Felicity Open API: {err}"
        ) from err

    if status in (401, 403):
        raise FelicityAuthError("Invalid Felicity Open API credentials")
    if status >= 500:
        raise FelicityConnectionError(f"Felicity Open API server error (HTTP {status})")
    if status >= 400:
        raise FelicityApiError(f"Felicity Open API login returned HTTP {status}")

    try:
        body = json.loads(text)
    except json.JSONDecodeError as err:
        _LOGGER.debug("Login returned non-JSON (HTTP %s)", status)
        raise FelicityApiError(
            "Felicity Open API returned a non-JSON login response"
        ) from err

    if not isinstance(body, dict):
        raise FelicityApiError("Unexpected Open API login response format")

    code = body.get("code")
    message = _login_reason(body)
    _LOGGER.debug(
        "Login response: code=%s message=%s",
        code,
        _redact(message, secrets) or "-",
    )

    if body.get("success") is False or (
        code is not None and str(code) not in _TRUE_CODES
    ):
        _raise_login_rejection(
            code,
            message,
            label="Felicity Open API",
            success_false=body.get("success") is False,
            secrets=secrets,
        )

    data = body.get("data")
    if not data:
        _LOGGER.warning(
            "Felicity Open API login returned no token data (code=%s)", code
        )
        # ``message`` is "Success" here, so it would hide the contract change.
        raise FelicityApiError("Felicity Open API returned no token data")

    if not isinstance(data, dict):
        raise FelicityApiError("Unexpected Open API login data format")

    token = _clean_text(data.get("token"))
    if not token:
        # The credentials were accepted (success envelope, token data present)
        # but the token is missing: a contract change, not a bad password.
        _LOGGER.warning("Felicity Open API accepted the login but returned no token")
        raise FelicityApiError("Felicity Open API did not return a token")

    refresh_token = _clean_text(data.get("refreshToken")) or ""
    token_expires_at = _to_epoch_seconds(data.get("tokenExpireTime"))
    ref_token_expires_at = _to_epoch_seconds(data.get("refTokenExpireTime"))

    return LoginResult(
        access_token=token,
        token_expires_at=token_expires_at,
        refresh_token=refresh_token,
        ref_token_expires_at=ref_token_expires_at,
    )


def create_api_client(
    session: aiohttp.ClientSession,
    config: FelicityClientConfig,
    *,
    token_update_cb: Callable[[OAuth2Tokens], Awaitable[None] | None] | None = None,
) -> FelicityApiClient | DemoFelicityApiClient:
    """Create the demo client only for demo entries, otherwise the real client.

    A login entry without a usable token must fail loudly (``FelicityAuthError``
    → ``ConfigEntryAuthFailed`` → reauth). Falling back to simulated values would
    fabricate data, which AGENTS §3.1 forbids.
    """
    if config.auth_mode == AUTH_MODE_DEMO:
        return DemoFelicityApiClient(grid_power_sign=config.grid_power_sign)
    return FelicityApiClient(session, config, token_update_cb=token_update_cb)
