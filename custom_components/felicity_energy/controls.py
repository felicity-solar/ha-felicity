"""Write-side rules for the opt-in control entities.

The integration reads by default. When the user enables ``enable_controls``,
``select``/``number`` entities may send ``POST /openApi/cmd/deviceSetting``.
Everything the customer confirmed on 2026-11-13 lives here, deliberately
outside Home Assistant so it is testable without a running instance:

* only masters and stand-alone devices are writable (never slaves, never an
  unknown role),
* at most two writes per minute and device,
* only local values pass that the model actually allows — the API does not
  reject out-of-range values,
* only the changed field is sent.
"""

from __future__ import annotations

import logging
import math
import time
from collections import defaultdict, deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Final, Protocol

from .api_cloud import (
    FelicityApiError,
    FelicityConnectionError,
    FelicityOpenApiAccessError,
)
from .const import (
    DEVICE_ROLE_CACHE_SECONDS,
    SETTING_PARAMS_CACHE_SECONDS,
    WRITE_LIMIT_PER_WINDOW,
    WRITE_WINDOW_SECONDS,
)
from .device_ref import DeviceRef
from .modbus_profiles import ModbusProfileError
from .models import FelicityError
from .open_api import OPERATED_MODE_LABELS, DeviceRole, SettingParams

_LOGGER = logging.getLogger(__name__)


class FelicityWriteError(Exception):
    """A write was refused locally; no request was sent."""


class WriteThrottled(FelicityWriteError):
    """The device already received the maximum number of writes."""


class WriteRejected(FelicityWriteError):
    """The device role, the field or the value does not allow the write."""


@dataclass(slots=True, frozen=True)
class SettingField:
    """One writable numeric setting and its documented fallback range."""

    key: str
    api_field: str
    min_value: float
    max_value: float
    step: float = 1.0
    unit: str | None = None


# Documented ranges from the mapping specification (2026-11-10). They are the
# fallback only: when ``deviceSetting/params`` answers, its ``rang`` wins
# (customer rule of 2026-11-13 — the limits are model-dependent).
SETTING_FIELDS: Final[dict[str, SettingField]] = {
    "grid_auto_start_charge_soc": SettingField(
        key="grid_auto_start_charge_soc",
        api_field="gridAutoStartChargeSoc",
        min_value=0.0,
        max_value=100.0,
        unit="%",
    ),
    "grid_auto_exit_charge_soc": SettingField(
        key="grid_auto_exit_charge_soc",
        api_field="gridAutoExitChargeSoc",
        min_value=5.0,
        max_value=100.0,
        unit="%",
    ),
    "gen_auto_start_charge_soc": SettingField(
        key="gen_auto_start_charge_soc",
        api_field="genAutoStartChargeSoc",
        min_value=0.0,
        max_value=100.0,
        unit="%",
    ),
    "gen_auto_exit_charge_soc": SettingField(
        key="gen_auto_exit_charge_soc",
        api_field="genAutoExitChargeSoc",
        min_value=5.0,
        max_value=100.0,
        unit="%",
    ),
    "battery_max_charged_current": SettingField(
        key="battery_max_charged_current",
        api_field="batteryMaxChargedCurrent",
        min_value=0.0,
        max_value=55.0,
        unit="A",
    ),
    "battery_max_discharge_current": SettingField(
        key="battery_max_discharge_current",
        api_field="batteryMaxDischargeCurrent",
        min_value=0.0,
        max_value=55.0,
        unit="A",
    ),
}


# Cross-field rule: a start threshold must stay below its stop threshold. The
# device rejects a contradictory pair with an opaque "Failed to send command.";
# validate it before sending.
_START_TO_STOP: Final[dict[str, str]] = {
    "grid_auto_start_charge_soc": "grid_auto_exit_charge_soc",
    "gen_auto_start_charge_soc": "gen_auto_exit_charge_soc",
}
_PAIR_LABELS: Final[dict[str, str]] = {
    "grid_auto_start_charge_soc": "Grid charging start SOC",
    "grid_auto_exit_charge_soc": "Grid charging stop SOC",
    "gen_auto_start_charge_soc": "Generator start SOC",
    "gen_auto_exit_charge_soc": "Generator stop SOC",
}


class SettingWriteClient(Protocol):
    """The client methods the write path needs."""

    async def async_write_device_setting(
        self, device_sn: str, content: Mapping[str, Any]
    ) -> None: ...

    async def async_get_device_setting(self, device_sn: str) -> Any: ...

    async def async_get_device_role(
        self, plant_id: str, device_sn: str
    ) -> DeviceRole | None: ...

    async def async_get_device_type_codes(
        self, plant_id: str, device_sn: str
    ) -> tuple[str | None, str | None]: ...

    async def async_get_device_setting_params(
        self, type_code: str, sub_type_code: str
    ) -> SettingParams: ...


class RefWriteRouter(Protocol):
    """Profile-backed write transport for one DeviceRef."""

    def supports_writes(self, ref: DeviceRef) -> bool: ...

    def settings_for(self, ref: DeviceRef) -> SettingParams: ...

    async def async_encode(self, ref: DeviceRef, key: str, value: object) -> Any: ...

    async def async_read_current(self, ref: DeviceRef, key: str) -> Any: ...

    async def async_write_raw(self, ref: DeviceRef, key: str, raw: Any) -> None: ...


class DeviceWriteController:
    """Apply the customer's write rules for one account."""

    def __init__(
        self,
        client: SettingWriteClient,
        *,
        modbus_router: RefWriteRouter | None = None,
        time_source: Callable[[], float] = time.monotonic,
    ) -> None:
        self._client = client
        self._modbus_router = modbus_router
        self._time = time_source
        self._writes: dict[str, deque[float]] = defaultdict(deque)
        self._roles: dict[tuple[str, str], tuple[DeviceRole | None, float]] = {}
        self._params: dict[tuple[str, str], tuple[SettingParams, float]] = {}

    async def async_write_number(
        self,
        key: str,
        value: float | int,
        *,
        plant_id: str,
        device_sn: str,
    ) -> None:
        """Validate and write one numeric setting."""
        field = SETTING_FIELDS.get(key)
        if field is None:
            raise WriteRejected(f"Unknown setting {key!r}")
        number = float(value)
        if not math.isfinite(number):
            raise WriteRejected(f"{key} must be a finite number")

        settings = await self.async_get_settings(plant_id, device_sn)
        allowed = settings.ranges.get(field.api_field)
        low = allowed.min_value if allowed is not None else field.min_value
        high = allowed.max_value if allowed is not None else field.max_value
        if not low <= number <= high:
            raise WriteRejected(
                f"{field.api_field} must be between {low:g} and {high:g}"
            )

        await self._async_write(
            plant_id,
            device_sn,
            field.api_field,
            _as_json_number(number),
            attribute=field.key,
        )

    async def async_write_mode(
        self, mode: int, *, plant_id: str, device_sn: str
    ) -> None:
        """Write ``operatedMode`` (the only mode the vendor supports)."""
        if mode not in OPERATED_MODE_LABELS:
            raise WriteRejected(
                f"operatedMode must be one of {sorted(OPERATED_MODE_LABELS)}"
            )
        await self._async_write(
            plant_id,
            device_sn,
            "operatedMode",
            int(mode),
            attribute="operated_mode",
        )

    async def async_write_settings(
        self,
        settings: Mapping[str, Any],
        *,
        plant_id: str,
        device_sn: str,
    ) -> dict[str, list[str]]:
        """Apply several changed settings in one POST (dashboard Save).

        The customer's rule is "only send parameters you changed": one request
        may therefore carry every changed field, which also keeps a multi-field
        change inside the two-writes-per-minute budget. Unchanged fields are
        skipped and consume no slot.
        """
        if not settings:
            raise WriteRejected("No settings submitted")

        params = await self.async_get_settings(plant_id, device_sn)
        current = await self._async_current_setting(device_sn)
        if current is None:
            # Read-first is a safety rule: without the current values we cannot
            # tell changed from unchanged, so nothing is sent.
            raise WriteRejected("Could not read the current settings; write aborted")
        content: dict[str, Any] = {}
        changed: list[str] = []
        skipped: list[str] = []
        provided: dict[str, float] = {}

        for key, value in settings.items():
            if key == "operated_mode":
                code = self._mode_code(value, params)
                if current is not None and current.operated_mode == code:
                    skipped.append(key)
                    continue
                content["operatedMode"] = code
                changed.append(key)
                continue

            field = SETTING_FIELDS.get(key)
            if field is None:
                raise WriteRejected(f"Unknown setting {key!r}")
            try:
                number = float(value)
            except (TypeError, ValueError) as err:
                raise WriteRejected(f"{key} must be a number") from err
            if not math.isfinite(number):
                raise WriteRejected(f"{key} must be a finite number")

            allowed = params.ranges.get(field.api_field)
            low = allowed.min_value if allowed is not None else field.min_value
            high = allowed.max_value if allowed is not None else field.max_value
            if not low <= number <= high:
                raise WriteRejected(
                    f"{field.api_field} must be between {low:g} and {high:g}"
                )

            reported = getattr(current, key, None) if current is not None else None
            if reported is not None and float(reported) == number:
                skipped.append(key)
                continue

            content[field.api_field] = _as_json_number(number)
            provided[key] = number
            changed.append(key)

        self._validate_pairs(provided, current)

        if not content:
            return {"changed": [], "skipped": sorted(skipped)}

        await self._async_ensure_writable(plant_id, device_sn)
        self._check_throttle(device_sn)
        await self._client.async_write_device_setting(device_sn, content)
        return {"changed": sorted(changed), "skipped": sorted(skipped)}

    # -- DeviceRef-based path (Modbus) -------------------------------------

    def _ref_router(self, ref: DeviceRef) -> RefWriteRouter:
        router = self._modbus_router
        if router is None or not ref.is_modbus:
            raise WriteRejected("This device has no profile-backed write router")
        if not router.supports_writes(ref):
            raise WriteRejected(f"Device {ref.device_key!r} is read-only")
        return router

    def supports_writes_for(self, ref: DeviceRef) -> bool:
        """Whether a profile-backed device may create control entities."""
        router = self._modbus_router
        return router is not None and ref.is_modbus and router.supports_writes(ref)

    def settings_for_ref(self, ref: DeviceRef) -> SettingParams:
        """Return profile ranges/labels for a Modbus device, else empty.

        Used by the number/select platforms to decide which control entities
        exist. It never reads a register and never raises for a read-only
        device: the caller checks ``supports_writes`` separately.
        """
        router = self._modbus_router
        if router is None or not ref.is_modbus:
            return SettingParams()
        return router.settings_for(ref)

    async def async_write_setting_for(
        self, key: str, value: object, *, ref: DeviceRef
    ) -> None:
        """Validate, read first and write one profile field on a Modbus device."""
        router = self._ref_router(ref)
        try:
            raw = await router.async_encode(ref, key, value)
        except ModbusProfileError as err:
            raise WriteRejected(str(err)) from err
        current = await self._async_read_current(router, ref, key)
        if current is None:
            raise WriteRejected("Could not read the current register; write aborted")
        if current == raw:
            return
        self._check_throttle(ref.device_key)
        await router.async_write_raw(ref, key, raw)

    async def async_write_number_for(
        self, key: str, value: float | int, *, ref: DeviceRef
    ) -> None:
        """Write one numeric setting selected by DeviceRef."""
        await self.async_write_setting_for(key, value, ref=ref)

    async def async_write_mode_for(self, mode: str | int, *, ref: DeviceRef) -> None:
        """Write the operating mode selected by DeviceRef."""
        await self.async_write_setting_for("operated_mode", mode, ref=ref)

    async def async_write_settings_for(
        self, settings: Mapping[str, Any], *, ref: DeviceRef
    ) -> dict[str, list[str]]:
        """Write changed profile fields on one Modbus device in one throttle slot."""
        if not settings:
            raise WriteRejected("No settings submitted")
        router = self._ref_router(ref)
        encoded: dict[str, Any] = {}
        for key, value in settings.items():
            try:
                encoded[key] = await router.async_encode(ref, key, value)
            except ModbusProfileError as err:
                raise WriteRejected(str(err)) from err
        changed: dict[str, Any] = {}
        skipped: list[str] = []
        current_raw: dict[str, Any] = {}
        for key, raw in encoded.items():
            current = await self._async_read_current(router, ref, key)
            if current is None:
                raise WriteRejected(
                    f"Could not read register for {key!r}; write aborted"
                )
            current_raw[key] = current
            if current == raw:
                skipped.append(key)
            else:
                changed[key] = raw
        if changed:
            await self._validate_raw_pairs(router, ref, changed, current_raw, settings)
        if not changed:
            return {"changed": [], "skipped": sorted(skipped)}
        self._check_throttle(ref.device_key)
        for key, raw in changed.items():
            await router.async_write_raw(ref, key, raw)
        return {"changed": sorted(changed), "skipped": sorted(skipped)}

    async def _async_read_current(
        self, router: RefWriteRouter, ref: DeviceRef, key: str
    ) -> Any:
        """Read the current register; a failed read aborts the write."""
        try:
            return await router.async_read_current(ref, key)
        except (FelicityError, TimeoutError) as err:
            raise WriteRejected(
                f"Could not read register for {key!r}; write aborted"
            ) from err

    async def _validate_raw_pairs(
        self,
        router: RefWriteRouter,
        ref: DeviceRef,
        changed: Mapping[str, Any],
        current_raw: Mapping[str, Any],
        settings: Mapping[str, Any],
    ) -> None:
        """Keep start thresholds below stop thresholds for Modbus writes."""
        for start, stop in _START_TO_STOP.items():
            if start not in settings and stop not in settings:
                continue
            values: dict[str, Any] = {}
            for key in (start, stop):
                if key in changed:
                    values[key] = changed[key]
                elif key in current_raw:
                    values[key] = current_raw[key]
                else:
                    values[key] = await self._async_read_current(router, ref, key)
            if values[start] is None or values[stop] is None:
                continue
            if float(values[start]) >= float(values[stop]):
                raise WriteRejected(
                    f"{_PAIR_LABELS[start]} ({values[start]:g}) must be lower "
                    f"than {_PAIR_LABELS[stop]} ({values[stop]:g})"
                )

    def _mode_code(self, value: Any, params: SettingParams) -> int:
        """Resolve a select label or a numeric code to the wire code."""
        labels = params.mode_labels or OPERATED_MODE_LABELS
        code: int | None = None
        if isinstance(value, bool):
            code = None
        elif isinstance(value, int):
            code = value
        elif isinstance(value, str):
            text = value.strip()
            if text.isdigit():
                code = int(text)
            else:
                code = {label: code for code, label in labels.items()}.get(text)
        if code is None or code not in labels:
            raise WriteRejected(f"operatedMode must be one of {sorted(labels)}")
        return code

    async def _async_current_setting(self, device_sn: str) -> Any | None:
        """Return the device's current settings, or None when unreadable."""
        try:
            return await self._client.async_get_device_setting(device_sn)
        except (
            FelicityApiError,
            FelicityConnectionError,
            FelicityOpenApiAccessError,
        ):
            return None

    async def _async_write(
        self,
        plant_id: str,
        device_sn: str,
        api_field: str,
        value: int | float,
        *,
        attribute: str,
    ) -> None:
        """Read first, then write only if the value really changes."""
        await self._async_ensure_writable(plant_id, device_sn)
        setting = await self._async_current_setting(device_sn)
        if setting is None:
            raise WriteRejected("Could not read the current setting; write aborted")
        current = getattr(setting, attribute, None)
        if current is None:
            raise WriteRejected("Could not read the current setting; write aborted")
        if float(current) == float(value):
            # Already set: no write, no slot consumed (customer answer 4.2:
            # read first, write later — and never send a no-op).
            return
        self._validate_pairs({attribute: float(value)}, setting)
        self._check_throttle(device_sn)
        await self._client.async_write_device_setting(device_sn, {api_field: value})

    def _validate_pairs(self, provided: Mapping[str, float], current: Any) -> None:
        """Enforce start SOC < stop SOC for the submitted/current values."""
        for start, stop in _START_TO_STOP.items():
            values: dict[str, float | None] = {}
            for key in (start, stop):
                if key in provided:
                    values[key] = provided[key]
                elif current is not None:
                    reported = getattr(current, key, None)
                    values[key] = float(reported) if reported is not None else None
                else:
                    values[key] = None
            if values[start] is None or values[stop] is None:
                continue
            if values[start] >= values[stop]:
                raise WriteRejected(
                    f"{_PAIR_LABELS[start]} ({values[start]:g}) must be lower "
                    f"than {_PAIR_LABELS[stop]} ({values[stop]:g})"
                )

    async def _async_current_value(
        self, device_sn: str, attribute: str
    ) -> float | int | None:
        """Return the value the device reports right now, if readable.

        A failing read must not block the write: only the changed field is
        sent, so there is nothing to overwrite. An expired token still
        propagates to the reauth flow.
        """
        setting = await self._async_current_setting(device_sn)
        return getattr(setting, attribute, None) if setting is not None else None

    async def _async_ensure_writable(self, plant_id: str, device_sn: str) -> None:
        role = await self._async_role(plant_id, device_sn)
        if role in (DeviceRole.MASTER, DeviceRole.STANDALONE):
            return
        if role is None:
            raise WriteRejected(
                f"Role of device {device_sn} is unknown; refusing to write"
            )
        raise WriteRejected(
            f"Device {device_sn} is a slave; only masters and stand-alone "
            "devices accept commands"
        )

    def _check_throttle(self, device_sn: str) -> None:
        now = self._time()
        events = self._writes[device_sn]
        while events and now - events[0] >= WRITE_WINDOW_SECONDS:
            events.popleft()
        if len(events) >= WRITE_LIMIT_PER_WINDOW:
            retry = WRITE_WINDOW_SECONDS - (now - events[0])
            raise WriteThrottled(
                f"At most {WRITE_LIMIT_PER_WINDOW} writes per "
                f"{WRITE_WINDOW_SECONDS} s; retry in {max(1, round(retry))} s"
            )
        # Count the attempt before the request: a failed write still used one
        # of the two slots the cloud allows.
        events.append(now)

    async def _async_role(self, plant_id: str, device_sn: str) -> DeviceRole | None:
        key = (plant_id, device_sn)
        now = self._time()
        cached = self._roles.get(key)
        if cached is not None and now - cached[1] < DEVICE_ROLE_CACHE_SECONDS:
            return cached[0]
        role = await self._client.async_get_device_role(plant_id, device_sn)
        self._roles[key] = (role, now)
        return role

    async def async_get_settings(self, plant_id: str, device_sn: str) -> SettingParams:
        """Return the device's ranges and mode labels, cached for an hour.

        The numeric type codes come from ``devices/list``; the params answer
        is per model. A failing endpoint falls back to the documented ranges
        (empty here); an expired token still propagates to the reauth flow.
        """
        key = (plant_id, device_sn)
        now = self._time()
        cached = self._params.get(key)
        if cached is not None and now - cached[1] < SETTING_PARAMS_CACHE_SECONDS:
            return cached[0]
        settings = SettingParams()
        try:
            type_code, sub_type_code = await self._client.async_get_device_type_codes(
                plant_id, device_sn
            )
            if type_code and sub_type_code:
                settings = await self._client.async_get_device_setting_params(
                    type_code, sub_type_code
                )
        except (
            FelicityApiError,
            FelicityConnectionError,
            FelicityOpenApiAccessError,
        ):
            # A missing answer must not block a write the documented fallback
            # range allows.
            settings = SettingParams()
        self._params[key] = (settings, now)
        return settings


def _as_json_number(value: float) -> int | float:
    """Send ``50.0`` as ``50`` but keep genuine fractions."""
    return int(value) if value.is_integer() else value


__all__ = [
    "SETTING_FIELDS",
    "DeviceWriteController",
    "FelicityWriteError",
    "SettingField",
    "WriteRejected",
    "WriteThrottled",
]
