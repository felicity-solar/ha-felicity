"""Modbus implementation of the write router used by DeviceWriteController.

The router never counts writes or makes policy decisions.  It converts a
profile field to a raw register value, reads the current value first and writes
exactly one register/coil.  The controller owns role/throttle/read-back policy.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from .device_ref import DeviceRef
from .modbus_profiles import (
    encode_current_value,
    encode_write_value,
)
from .models import FelicityError
from .open_api import SettingParams, SettingRange

if TYPE_CHECKING:
    from .modbus_provider import FelicityModbusProvider


class ModbusWriteRouter:
    """Translate controller writes into profile-validated Modbus register writes."""

    def __init__(self, provider: FelicityModbusProvider) -> None:
        self._provider = provider

    def supports_writes(self, ref: DeviceRef) -> bool:
        return self._provider.capabilities_for(ref).supports_writes

    def settings_for(self, ref: DeviceRef) -> SettingParams:
        """Expose ranges and mode labels declared by the verified profile."""
        from .controls import SETTING_FIELDS

        profile = self._provider._profile_for(ref)
        ranges: dict[str, SettingRange] = {}
        for key, spec in profile.writes.items():
            if spec.minimum is None or spec.maximum is None:
                continue
            allowed = SettingRange(min_value=spec.minimum, max_value=spec.maximum)
            ranges[key] = allowed
            field = SETTING_FIELDS.get(key)
            if field is not None and field.api_field != key:
                ranges[field.api_field] = allowed
        mode_spec = profile.writes.get("operated_mode")
        labels = dict(mode_spec.labels) if mode_spec is not None else {}
        return SettingParams(ranges=ranges, mode_labels=labels)

    async def async_encode(self, ref: DeviceRef, key: str, value: object) -> Any:
        """Validate a user value and return the raw wire value."""
        profile = self._provider._profile_for(ref)
        return encode_write_value(profile, key, value)

    async def _run(
        self, ref: DeviceRef, action: Callable[[Any], Awaitable[Any]]
    ) -> Any:
        """Execute one device I/O step and map third-party Modbus errors."""
        try:
            device = await self._provider.async_get_device(ref)
            return await action(device)
        except FelicityError:
            raise
        except Exception as err:
            raise self._provider._translate(
                err, address=self._provider.endpoint_for(ref)
            ) from err

    async def async_read_current(self, ref: DeviceRef, key: str) -> Any:
        """Read and normalise the current value to the same raw form."""
        profile = self._provider._profile_for(ref)
        current = await self._run(ref, lambda device: device.async_read_setting(key))
        return encode_current_value(profile, key, current)

    async def async_write_raw(self, ref: DeviceRef, key: str, raw: Any) -> None:
        """Write one pre-encoded register through the device's raw write path.

        ``raw`` is already the wire value produced by :meth:`async_encode`;
        the device re-checks role and writability and un-scales only as far as
        ``Component.write`` needs, so a scaled field is not scaled twice.
        """
        await self._run(ref, lambda device: device.async_write_raw(key, raw))
