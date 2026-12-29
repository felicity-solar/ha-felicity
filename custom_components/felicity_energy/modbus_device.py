"""Pure Modbus device model built on ``modbus_connection.model.Component``.

The device knows only a :class:`modbus_connection.ModbusUnit`; it never imports
Home Assistant and never opens a connection.  Profile descriptors are turned
into a cached ``Component`` subclass because the third-party model discovers
fields via ``__init_subclass__``.  ``FelicityModbusDevice(unit, profile=...)``
looks like one class to callers while each profile gets its own field layout.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from modbus_connection.exceptions import IllegalDataAddressError, IllegalFunctionError
from modbus_connection.model import (
    Component,
    RegisterField,
    boolean,
    coil,
    discrete_input,
    float32,
    gauge,
    int32,
    string,
    uint32,
)

from .modbus_profiles import (
    DAY_ENERGY_FIELDS,
    LEGACY_ENERGY_FIELDS,
    OPTIONAL_ENERGY_BLOCKS,
    AlarmSpec,
    ModbusProfile,
    RegisterSpec,
    device_info_for_serial,
    encode_current_value,
    encode_write_value,
    is_writable_role,
    role_from_code,
    validate_profile,
)
from .models import FelicityApiError, FelicityNoDataError, FelicitySnapshot
from .open_api import (
    DEVICE_STATUS_NORMAL,
    WARN_TYPE_ALARM,
    WARN_TYPE_FAULT,
    DeviceWarn,
)

if TYPE_CHECKING:
    from modbus_connection import ModbusUnit

_LOGGER = logging.getLogger(__name__)

# Upper bound for a plausible monthly Home Load counter.  Some IVGM6K
# firmware returns a corrupt high word in 0x11F5/0x11F6 (21,027,425 kWh);
# such readings are discarded instead of being published.
_MAX_HOME_MONTH_KWH = 100_000.0
_MAX_HOME_LIFETIME_KWH = 1_000_000.0

_SNAPSHOT_FIELDS: tuple[str, ...] = (
    "solar_power_w",
    "battery_soc",
    "battery_power_w",
    "grid_power_w",
    "home_power_w",
    "grid_import_power_w",
    "grid_export_power_w",
    "solar_energy_kwh",
    "grid_import_energy_kwh",
    "grid_export_energy_kwh",
    "battery_charge_energy_kwh",
    "battery_discharge_energy_kwh",
    "home_energy_kwh",
    "solar_energy_month_kwh",
    "grid_import_energy_month_kwh",
    "grid_export_energy_month_kwh",
    "battery_charge_energy_month_kwh",
    "battery_discharge_energy_month_kwh",
    "home_energy_month_kwh",
    "work_mode",
    "device_status",
    "device_sn",
    "collector_sn",
    "device_model",
    "firmware_version",
    "rated_power_kwp",
    "operated_mode",
    "grid_auto_start_charge_soc",
    "grid_auto_exit_charge_soc",
    "gen_auto_start_charge_soc",
    "gen_auto_exit_charge_soc",
    "battery_max_charged_current",
    "battery_max_discharge_current",
    "heat_sink_temp_c",
    "ambient_temp_c",
)

_DEVICE_CLASSES: dict[str, type[FelicityModbusDevice]] = {}


class DecimalSerialField(RegisterField[str | None]):
    """Decode a serial stored as decimal four-digit groups plus a length word.

    The IVGM8K encodes ``02090600480000000001`` as 209, 600, 4800, 0 and 1 in
    ``0xF804``..``0xF808``; the last register holds the significant digit count
    (20). A group is zero padded to four digits, so the leading zeros of the
    serial survive. Invalid lengths or groups decode to ``None``.
    """

    def __init__(self, address: int, *, count: int, writable: bool = False) -> None:
        super().__init__(address, count=count, writable=writable)

    def decode(self, words: list[int], scale_exponent: int | None = None) -> str | None:
        if len(words) < 2:
            return None
        *groups, length = words
        if not 0 < length <= 4 * len(groups):
            return None
        if any(not 0 <= group <= 9999 for group in groups):
            return None
        return "".join(f"{group:04d}" for group in groups)[:length]


def _version_text(value: Any) -> str | None:
    """Render a register version code as text without inventing digits."""
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    text = str(value).strip()
    return text or None


def _serial_text(value: Any) -> str | None:
    """Keep a decoded serial only when it contains digits and is not blank."""
    if value is None:
        return None
    text = str(value).strip()
    return text if text and text.isdigit() else None


def _highest_temperature(first: Any, second: Any) -> float | None:
    """Return the hotter probe, or None when either reading is unavailable."""
    if first is None or second is None:
        return None
    try:
        return max(float(first), float(second))
    except (TypeError, ValueError):
        return None


def _first_bit_code(words: list[Any]) -> str | None:
    """Return the two-digit code of the lowest set bit across the words."""
    for index, word in enumerate(words):
        if word is None:
            continue
        try:
            value = int(word)
        except (TypeError, ValueError):
            continue
        if value <= 0:
            continue
        bit = (value & -value).bit_length() - 1
        if bit < 16:
            return f"{index * 16 + bit + 1:02d}"
    return None


def _make_field(spec: RegisterSpec) -> Any:
    """Translate a profile spec into a modbus_connection field descriptor."""
    common: dict[str, Any] = {"writable": spec.writable}
    match spec.kind:
        case "u16" | "s16":
            return gauge(
                spec.address,
                spec.scale,
                offset=spec.offset,
                signed=spec.kind == "s16",
                nan=spec.nan,
                unit=spec.unit,
                **common,
            )
        case "u32":
            return uint32(
                spec.address,
                scale=spec.scale,
                offset=spec.offset,
                nan=spec.nan,
                word_order=spec.word_order,
                unit=spec.unit,
                **common,
            )
        case "s32":
            return int32(
                spec.address,
                scale=spec.scale,
                offset=spec.offset,
                nan=spec.nan,
                word_order=spec.word_order,
                unit=spec.unit,
                **common,
            )
        case "f32":
            return float32(
                spec.address,
                scale=spec.scale,
                offset=spec.offset,
                word_order=spec.word_order,
                unit=spec.unit,
                **common,
            )
        case "boolean":
            return boolean(spec.address, nan=spec.nan, **common)
        case "string":
            return string(spec.address, spec.length, **common)
        case "serial_digits":
            return DecimalSerialField(
                spec.address, count=spec.length, writable=spec.writable
            )
        case "coil":
            return coil(spec.address, writable=spec.writable)
        case "discrete":
            return discrete_input(spec.address)
    raise AssertionError(f"unhandled register kind {spec.kind!r}")


def _profile_fingerprint(profile: ModbusProfile) -> str:
    """Stable cache key for a field layout; profile ids alone are not enough."""
    fields = tuple(sorted((name, repr(spec)) for name, spec in profile.fields.items()))
    sums = tuple(sorted((name, tuple(parts)) for name, parts in profile.sums.items()))
    balances = tuple(
        sorted(
            (name, tuple(balance.add), tuple(balance.subtract))
            for name, balance in profile.balances.items()
        )
    )
    identity = (
        repr(profile.identity.role),
        repr(profile.identity.serial),
        repr(profile.identity.model),
        repr(profile.identity.firmware),
        repr(profile.identity.device_type),
        repr(profile.identity.device_sub_type),
        repr(profile.identity.role_codes),
        repr(profile.identity.default_role),
        repr(profile.alarms),
    )
    writes = tuple(sorted((name, repr(spec)) for name, spec in profile.writes.items()))
    return (
        f"{profile.profile_id}|{profile.revision}|{fields}|{sums}|{balances}|"
        f"{writes}|{profile.supports_writes}|{identity}"
    )


def device_class_for_profile(profile: ModbusProfile) -> type[FelicityModbusDevice]:
    """Return (and cache) the Component subclass matching ``profile``."""
    validate_profile(profile)
    key = _profile_fingerprint(profile)
    cached = _DEVICE_CLASSES.get(key)
    if cached is not None:
        return cached

    attrs: dict[str, Any] = {}
    for name, spec in profile.fields.items():
        if profile.supports_writes and name in profile.writes:
            spec = replace(spec, writable=True)
        attrs[name] = _make_field(spec)
    if profile.identity.role is not None:
        attrs["_role_code"] = _make_field(profile.identity.role)
    if profile.identity.serial is not None:
        attrs["device_sn"] = _make_field(profile.identity.serial)
    if profile.identity.model is not None:
        attrs["device_model"] = _make_field(profile.identity.model)
    if profile.identity.firmware is not None:
        attrs["firmware_version"] = _make_field(profile.identity.firmware)
    if profile.identity.device_type is not None:
        attrs["_device_type_code"] = _make_field(profile.identity.device_type)
    if profile.identity.device_sub_type is not None:
        attrs["_device_sub_type_code"] = _make_field(profile.identity.device_sub_type)
    if profile.alarms is not None:
        attrs["_alarm_bits"] = _make_field(profile.alarms.register)
    for name, spec in profile.writes.items():
        if name not in attrs:
            attrs[name] = _make_field(
                RegisterSpec(
                    address=spec.address,
                    kind=spec.kind,
                    space="coil" if spec.kind == "coil" else profile.register_space,
                    writable=True,
                )
            )

    attrs.update(
        {
            "register_space": profile.register_space,
            "register_ranges": tuple(profile.read_blocks) or None,
            "_optional_read_blocks": OPTIONAL_ENERGY_BLOCKS.get(profile.profile_id, ()),
            "max_gap": profile.max_gap,
            "max_span": profile.max_span,
        }
    )
    cls = type(
        f"FelicityModbusDevice_{profile.profile_id}",
        (FelicityModbusDevice,),
        attrs,
    )
    _DEVICE_CLASSES[key] = cls
    return cls


class FelicityModbusDevice(Component):
    """One typed Modbus inverter; profile defines the register layout."""

    profile: ModbusProfile

    def __new__(cls, *args: Any, **kwargs: Any) -> FelicityModbusDevice:
        if cls is not FelicityModbusDevice:
            return object.__new__(cls)
        profile = kwargs.get("profile")
        if profile is None or not isinstance(profile, ModbusProfile):
            raise TypeError("FelicityModbusDevice requires a ModbusProfile")
        return object.__new__(device_class_for_profile(profile))

    def __init__(self, unit: ModbusUnit, *, profile: ModbusProfile) -> None:
        self.profile = profile
        self._optional_probed = False
        self.native_day_energy = True
        super().__init__(unit)

    async def async_update(self, *, notify: bool = True) -> None:
        """Probe optional day/month blocks once, then read the live layout."""
        if not self._optional_probed:
            await self._async_probe_optional_blocks()
        await super().async_update(notify=notify)

    async def _async_probe_optional_blocks(self) -> None:
        """Drop day/month blocks that the inverter refuses with a Modbus error.

        Some IVGM8K gateways/firmware do not serve these registers (exception
        code 2). One rejected address fails the entire read plan, so probe each
        optional block once and restrict the component to the blocks the device
        answers. Transient timeouts are deliberately not swallowed here.
        """
        blocks: tuple[tuple[int, int], ...] = getattr(self, "_optional_read_blocks", ())
        if not blocks:
            self._optional_probed = True
            return
        rejected: list[tuple[int, int]] = []
        for start, end in blocks:
            try:
                await self.modbus_unit.read_holding_registers(start, end - start + 1)
            except (IllegalDataAddressError, IllegalFunctionError) as err:
                # Only an unsupported address/function means the firmware does
                # not serve the block. Transient errors (timeout, busy, gateway
                # failure) must propagate so the poll fails and probing retries.
                rejected.append((start, end))
                _LOGGER.debug(
                    "Optional day/month energy block 0x%04X-0x%04X unavailable: %s",
                    start,
                    end,
                    err,
                )
        # Reaching this point means every block either answered or was
        # definitively rejected; the layout does not need to be probed again.
        self._optional_probed = True
        if not rejected:
            return
        unsupported = {
            name
            for name, spec in self._register_fields.items()
            if any(
                spec.address <= end and spec.address + spec.count - 1 >= start
                for start, end in rejected
            )
        }
        if unsupported:
            self.restrict_fields(set(self._register_fields) - unsupported)
        self.native_day_energy = bool(DAY_ENERGY_FIELDS & set(self._register_fields))
        _LOGGER.warning(
            "Inverter omits %d optional day/month energy block(s) (%s); "
            "the unsupported counters stay unknown",
            len(rejected),
            ", ".join(f"0x{start:04X}-0x{end:04X}" for start, end in rejected),
        )

    # -- read helpers --------------------------------------------------------
    def _raw(self, name: str) -> Any:
        return getattr(self, name, None)

    def legacy_energy(self) -> dict[str, float]:
        """Return the lifetime counters when the day/month registers are absent.

        Older firmware rejects the day/month map but still serves the
        cumulative registers.  The tracker derives day/month deltas from these
        values, so a missing register simply omits its channel.
        """
        values: dict[str, float] = {}
        solar_parts = [
            float(value)
            for value in (self._raw("pv1_energy_kwh"), self._raw("pv2_energy_kwh"))
            if value is not None
        ]
        if solar_parts:
            values["solar_kwh"] = math.fsum(solar_parts)
        for target, field_name in LEGACY_ENERGY_FIELDS.items():
            raw = self._raw(field_name)
            if field_name == "home_total_energy_kwh":
                raw = self._plausible_home_total()
            if raw is not None:
                values[target] = float(raw)
        return values

    @staticmethod
    def _timestamp(value: Any) -> datetime | None:
        if value is None or isinstance(value, bool):
            return None
        try:
            epoch = float(value)
        except (TypeError, ValueError):
            return None
        if epoch <= 0 or not epoch < 3_000_000_000:
            return None
        try:
            return datetime.fromtimestamp(epoch, tz=UTC)
        except (OSError, OverflowError, ValueError):
            return None

    def _labelled(self, name: str) -> str | None:
        raw = self._raw(name)
        if raw is None:
            return None
        labels = self.profile.labels.get(name)
        if labels is None:
            return str(raw)
        try:
            key = int(raw)
        except (TypeError, ValueError):
            return str(raw)
        return labels.get(key, str(raw))

    def _warnings(self, serial: str | None) -> tuple[tuple[DeviceWarn, ...], bool]:
        fault_words = [self._raw(f"fault_word_{index}") for index in range(6)]
        warning_words = [self._raw(f"warning_word_{index}") for index in range(6)]
        if (
            "fault_word_0" in self.profile.fields
            or "warning_word_0" in self.profile.fields
        ):
            if not any(word is not None for word in fault_words + warning_words):
                return (), False
            fault = _first_bit_code(fault_words)
            warning = _first_bit_code(warning_words)
            # Fault and alarm are independent states: report both so the two
            # sensors can show them at the same time without hiding either.
            warnings: list[DeviceWarn] = []
            if fault is not None:
                warnings.append(
                    DeviceWarn(
                        device_sn=serial,
                        name=fault,
                        kind=WARN_TYPE_FAULT,
                        code=fault,
                    )
                )
            if warning is not None:
                warnings.append(
                    DeviceWarn(
                        device_sn=serial,
                        name=warning,
                        kind=WARN_TYPE_ALARM,
                        code=warning,
                    )
                )
            return tuple(warnings), True
        alarm: AlarmSpec | None = self.profile.alarms
        if alarm is None:
            return (), False
        raw = self._raw("_alarm_bits")
        if raw is None:
            return (), False
        try:
            bits = int(raw)
        except (TypeError, ValueError):
            return (), False
        warnings = tuple(
            DeviceWarn(
                device_sn=serial,
                name=label,
                kind=alarm.kind,
                code=str(bit),
            )
            for bit, label in sorted(alarm.labels.items())
            if bits & (1 << bit)
        )
        return warnings, True

    def verified_role(self) -> str:
        """Return the role from identity registers, never from a user hint.

        Profiles without a role register may declare the verified single-unit
        role explicitly in their profile; an undeclared role stays unknown.
        """
        if self.profile.identity.role is None:
            return self.profile.identity.default_role or "unknown"
        return role_from_code(self.profile, self._raw("_role_code"))

    def device_class_codes(self) -> tuple[int | None, int | None]:
        """Return the read device type and subtype, or ``None`` when absent."""

        def whole(value: Any) -> int | None:
            if value is None or isinstance(value, bool):
                return None
            try:
                code = int(value)
            except (TypeError, ValueError, OverflowError):
                return None
            return code if 0 <= code <= 0xFFFF else None

        return (
            whole(self._raw("_device_type_code")),
            whole(self._raw("_device_sub_type_code")),
        )

    def _summed(self, name: str) -> float | None:
        """Add the declared parts of an aggregate field.

        A register that did not answer contributes nothing; the aggregate is
        ``None`` only when no part answered at all, so a value is never invented
        from an empty read.
        """
        parts = self.profile.sums.get(name) or ()
        answered = [
            float(value)
            for value in (self._raw(part) for part in parts)
            if value is not None
        ]
        if not answered:
            return None
        return math.fsum(answered)

    def _derived(self, name: str) -> float | None:
        """Return a snapshot value that may be a field, sum or balance."""
        if name in self.profile.balances:
            return self._balanced(name)
        if name in self.profile.sums:
            return self._summed(name)
        value = self._raw(name)
        return None if value is None else float(value)

    def _balanced(self, name: str) -> float | None:
        """Compute a measured-counter balance; ``None`` if any part is missing.

        A missing part keeps the whole value unknown instead of guessing one.
        """
        balance = self.profile.balances.get(name)
        if balance is None:
            return None
        added = [self._derived(part) for part in balance.add]
        subtracted = [self._derived(part) for part in balance.subtract]
        if any(value is None for value in added + subtracted):
            return None
        return math.fsum(added) - math.fsum(subtracted)

    def _plausible_home_total(self) -> float | None:
        """Return the lifetime Home Load counter only when it is plausible."""
        raw = self._raw("home_total_energy_kwh")
        if raw is None:
            return None
        value = float(raw)
        if value < 0 or value > _MAX_HOME_LIFETIME_KWH:
            _LOGGER.debug(
                "Rejecting implausible HomeLoad lifetime counter %.1f kWh", value
            )
            return None
        return value

    def _plausible_home_month(self, month: float | None) -> float | None:
        """Reject corrupt Home Load month readings instead of publishing them.

        The lifetime Home Load counter (0x11AF/0x11B0) is read in the base
        block and bounds the month counter.  Returning ``None`` lets the
        energy tracker fall back to summing the measured day totals.
        """
        lifetime = self._plausible_home_total()
        if month is None or month < 0 or month > _MAX_HOME_MONTH_KWH:
            if month is not None:
                _LOGGER.debug(
                    "Rejecting implausible HomeLoad month counter %.1f kWh", month
                )
            return None
        if lifetime is not None and month > float(lifetime) + 1.0:
            _LOGGER.debug(
                "Rejecting HomeLoad month counter %.1f kWh above lifetime %.1f kWh",
                month,
                float(lifetime),
            )
            return None
        return month

    def to_snapshot(self) -> FelicitySnapshot:
        """Build the shared snapshot; absent values stay ``None``."""
        serial = self._raw("device_sn") or None
        warnings, warnings_available = self._warnings(serial)
        values: dict[str, Any] = {}
        for name in _SNAPSHOT_FIELDS:
            if name in self.profile.balances:
                values[name] = self._balanced(name)
            elif name in self.profile.sums:
                values[name] = self._summed(name)
            elif name in {"work_mode"}:
                values[name] = self._labelled(name)
            else:
                values[name] = self._raw(name)
        values["home_energy_month_kwh"] = self._plausible_home_month(
            values.get("home_energy_month_kwh")
        )
        values["home_total_energy_kwh"] = self._plausible_home_total()
        # The snapshot is built immediately after a successful register read.
        # Profiles without a device timestamp use that read time, so the
        # device-info card shows when the values were last refreshed.
        reported = self._timestamp(self._raw("last_reported"))
        values["last_reported"] = (
            reported if reported is not None else datetime.now(UTC)
        )
        values["device_sn"] = serial
        values["collector_sn"] = _serial_text(values.get("collector_sn"))
        if "battery_soc_2" in self.profile.fields and values.get("battery_soc") is None:
            values["battery_soc"] = self._raw("battery_soc_2")
        if (
            "heat_sink_temp_a" in self.profile.fields
            and "heat_sink_temp_b" in self.profile.fields
        ):
            values["heat_sink_temp_c"] = _highest_temperature(
                self._raw("heat_sink_temp_a"), self._raw("heat_sink_temp_b")
            )
        # A Modbus snapshot only exists after a successful register read: from
        # the integration's point of view a connected device is online. When a
        # poll fails the coordinator marks the entities unavailable instead.
        values["device_status"] = DEVICE_STATUS_NORMAL
        firmware = self._raw("firmware_version")
        if firmware is None:
            firmware = self._raw("fw_version")
        values["firmware_version"] = _version_text(firmware)
        if serial is not None:
            model, rated_kwp = device_info_for_serial(serial)
            if values.get("device_model") is None:
                values["device_model"] = model
            if values.get("rated_power_kwp") is None:
                values["rated_power_kwp"] = rated_kwp
        return FelicitySnapshot(
            source="modbus",
            warnings=warnings,
            warnings_available=warnings_available,
            **values,
        )

    # -- write helpers -------------------------------------------------------
    async def async_read_setting(self, field: str) -> Any:
        """Read the current value from the device before any write."""
        await self.async_update()
        value = self._raw(field)
        if value is None:
            raise FelicityNoDataError(
                f"Modbus profile {self.profile.profile_id} could not read {field!r}"
            )
        return value

    def _wire_value(self, name: str, raw: object) -> object:
        """Turn a raw register value back into the value ``Component.write`` takes.

        ``Component.write`` applies the field's own scale and offset, so an
        already-converted raw value must be turned back into engineering units
        first.  Passing the raw value through would scale a register twice and
        write a wrong number.
        """
        resolved = self.resolved_fields.get(name)
        if resolved is None:
            raise FelicityApiError(
                f"field {name!r} is not in profile {self.profile.profile_id}"
            )
        field = resolved.field
        scale = getattr(field, "scale", None)
        if scale is None:
            return raw
        if getattr(field, "scale_register", None) is not None:
            raise FelicityApiError(
                f"field {name!r} is scaled by a register; the profile cannot"
                " write it as a raw value"
            )
        offset = getattr(field, "offset", 0.0) or 0.0
        return float(raw) * scale + offset  # type: ignore[arg-type]

    def _check_writable(self, field: str) -> None:
        """Repeat the profile and role guard for direct callers."""
        if not self.profile.supports_writes or field not in self.profile.writes:
            raise FelicityApiError(
                f"field {field!r} is not writable in profile {self.profile.profile_id}"
            )
        role = self.verified_role()
        if not is_writable_role(role):  # type: ignore[arg-type]
            raise FelicityApiError(
                f"write to {field!r} denied: role {role!r} is not verified"
            )

    async def async_write_raw(self, field: str, raw: object) -> None:
        """Write one pre-encoded raw wire value without re-scaling it."""
        self._check_writable(field)
        await self.write(field, self._wire_value(field, raw))

    async def async_write_setting(self, field: str, value: object) -> bool:
        """Apply one validated write; return False when the value already matches.

        The caller (``DeviceWriteController``) still owns role, throttle and
        read-back policy.  These checks are repeated here so a direct call can
        never bypass the data-sheet contract.
        """
        self._check_writable(field)
        raw = encode_write_value(self.profile, field, value)
        current = await self.async_read_setting(field)
        if encode_current_value(self.profile, field, current) == raw:
            return False
        await self.async_write_raw(field, raw)
        return True


def snapshot_field_names() -> tuple[str, ...]:
    """Expose the mapping table for tests and diagnostics."""
    return _SNAPSHOT_FIELDS


def declared_field_names(profile: ModbusProfile) -> Mapping[str, RegisterSpec]:
    """Expose the resolved profile layout for tests and diagnostics."""
    validate_profile(profile)
    return profile.fields
