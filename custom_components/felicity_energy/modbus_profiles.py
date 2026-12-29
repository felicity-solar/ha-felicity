"""Modbus register profiles.

A profile is the only place that may declare addresses, encodings, ranges and
labels.  ``VERIFIED_PROFILES`` carries the models whose register map is backed
by a vendor document (see ``docs/MODBUS_REGISTER_MAP.md``); the sample profile
below is invented, exported only for tests and must be opted into explicitly.

This module deliberately has no Home Assistant imports so profiles can be
validated in isolation.
"""

from __future__ import annotations

import csv
import logging
import math
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Final, Literal

from .models import ENERGY_DAY_FIELDS, FelicityApiError
from .open_api import OPERATED_MODE_LABELS, WORK_MODE_LABELS

_LOGGER = logging.getLogger(__name__)

RegisterSpace = Literal["holding", "input"]
RegisterKind = Literal[
    "u16",
    "s16",
    "u32",
    "s32",
    "f32",
    "boolean",
    "coil",
    "discrete",
    "string",
    "serial_digits",
]
DeviceRole = Literal["master", "standalone", "slave", "unknown"]
WordOrder = Literal["big", "little"]

WRITABLE_ROLES: Final[frozenset[DeviceRole]] = frozenset({"master", "standalone"})

# Device-class registers shared by every verified TCP profile.  The pair
# (device type, device subtype) identifies one concrete register layout; the
# major code selects a family table and the minor code optionally overlays it.
DEVICE_TYPE_REGISTER: Final[int] = 0xF800
DEVICE_SUB_TYPE_REGISTER: Final[int] = 0xF801
IVGM8K_DEVICE_TYPE: Final[int] = 0x151

# Device identity derived from the first ten digits of the register serial.
# The customer export ``data/product_model.csv`` maps ``product_code`` to the
# model and the nameplate power (``"8kW"``). It is read once at import time;
# no network or event-loop I/O is involved. Unknown prefixes stay absent, so
# no model or power is invented when the export has no row for a device.
_PRODUCT_MODEL_CSV: Final = Path(__file__).parent / "data" / "product_model.csv"
_RATED_KW_RE: Final = re.compile(r"(\d+(?:[.,]\d+)?)\s*kw", re.IGNORECASE)


def _rated_power_kwp(value: str | None) -> float | None:
    """Convert a CSV nameplate value such as ``29.9kW`` to kWp.

    An unreadable or empty value stays ``None``: a missing power must never
    become a guessed number.
    """
    match = _RATED_KW_RE.fullmatch((value or "").strip())
    if match is None:
        return None
    return float(match.group(1).replace(",", "."))


def _load_serial_prefix_info(
    path: Path = _PRODUCT_MODEL_CSV,
) -> Mapping[str, tuple[str, float]]:
    """Load ``product_code`` → (device_model, rated power kWp) from the CSV."""
    info: dict[str, tuple[str, float]] = {}
    try:
        with path.open(newline="", encoding="utf-8-sig") as handle:
            for row in csv.DictReader(handle):
                code = (row.get("product_code") or "").strip()
                model = (row.get("device_model") or "").strip()
                rated_kwp = _rated_power_kwp(row.get("nameplate_rated_power"))
                if len(code) != 10 or not code.isdigit() or not model:
                    continue
                if rated_kwp is None or code in info:
                    continue
                info[code] = (model, rated_kwp)
    except (OSError, csv.Error, UnicodeError) as err:
        _LOGGER.warning("Could not read product model export %s: %s", path.name, err)
    return MappingProxyType(info)


SERIAL_PREFIX_INFO: Mapping[str, tuple[str, float]] = _load_serial_prefix_info()


def device_info_for_serial(serial: str | None) -> tuple[str | None, float | None]:
    """Return model and rated power for a verified ten-digit serial prefix."""
    prefix = str(serial or "")[:10]
    if len(prefix) != 10 or not prefix.isdigit():
        return None, None
    info = SERIAL_PREFIX_INFO.get(prefix)
    if info is None:
        return None, None
    return info[0], info[1]


class ModbusProfileError(FelicityApiError):
    """A profile is malformed or a requested write is outside its contract."""


class UnsupportedModbusProfileError(ModbusProfileError):
    """The requested profile id is not available for production use."""


class UnknownModbusDeviceClassError(UnsupportedModbusProfileError):
    """The device-class registers do not belong to the requested profile."""


@dataclass(frozen=True, slots=True)
class RegisterSpec:
    """One typed register, coil or discrete input."""

    address: int
    kind: RegisterKind
    space: RegisterSpace | Literal["coil", "discrete"] = "holding"
    scale: float = 1.0
    offset: float = 0.0
    nan: int | tuple[int, ...] | None = None
    word_order: WordOrder = "big"
    length: int = 1
    writable: bool = False
    unit: str | None = None

    def __post_init__(self) -> None:
        if self.address < 0:
            raise ModbusProfileError("register address must not be negative")
        if self.length < 1:
            raise ModbusProfileError("register length must be at least 1")
        if not math.isfinite(self.scale) or self.scale <= 0:
            raise ModbusProfileError("register scale must be a positive finite number")
        if not math.isfinite(self.offset):
            raise ModbusProfileError("register offset must be finite")
        if self.kind == "string" and self.length < 2:
            raise ModbusProfileError("string registers need at least two words")
        if self.kind == "serial_digits" and self.length < 2:
            raise ModbusProfileError(
                "serial digits need value groups and a length register"
            )
        if (
            self.kind in {"u16", "s16", "boolean", "coil", "discrete"}
            and self.length != 1
        ):
            raise ModbusProfileError(f"{self.kind} registers use exactly one word")
        if self.kind in {"u32", "s32", "f32"} and self.length != 1:
            raise ModbusProfileError(
                f"{self.kind} derives its two/four words from the codec"
            )
        if self.kind in {"coil", "discrete"} and self.space not in {"coil", "discrete"}:
            raise ModbusProfileError(f"{self.kind} must live in a bit space")
        if self.kind not in {"coil", "discrete"} and self.space not in {
            "holding",
            "input",
        }:
            raise ModbusProfileError(f"{self.kind} must live in a register space")
        if self.nan is not None:
            values = (self.nan,) if isinstance(self.nan, int) else self.nan
            if not values:
                object.__setattr__(self, "nan", None)
            elif all(
                isinstance(value, int) and 0 <= value <= 0xFFFFFFFF for value in values
            ):
                object.__setattr__(
                    self,
                    "nan",
                    values if isinstance(self.nan, tuple) else tuple(values),
                )
            else:
                raise ModbusProfileError(
                    "sentinel values must be unsigned register words"
                )


@dataclass(frozen=True, slots=True)
class WriteSpec:
    """Range/labels and target register of one writable field."""

    address: int
    kind: RegisterKind = "u16"
    minimum: float | None = None
    maximum: float | None = None
    scale: float = 1.0
    offset: float = 0.0
    labels: Mapping[int, str] = field(default_factory=lambda: MappingProxyType({}))
    roles: frozenset[DeviceRole] = WRITABLE_ROLES

    def __post_init__(self) -> None:
        if self.address < 0:
            raise ModbusProfileError("write address must not be negative")
        if not math.isfinite(self.scale) or self.scale <= 0:
            raise ModbusProfileError("write scale must be a positive finite number")
        if not math.isfinite(self.offset):
            raise ModbusProfileError("write offset must be finite")
        if (
            self.minimum is not None
            and self.maximum is not None
            and self.minimum > self.maximum
        ):
            raise ModbusProfileError("write minimum must not exceed maximum")
        object.__setattr__(self, "labels", MappingProxyType(dict(self.labels)))


@dataclass(frozen=True, slots=True)
class IdentitySpec:
    """Registers used to verify a device and authorise writes."""

    role: RegisterSpec | None = None
    serial: RegisterSpec | None = None
    model: RegisterSpec | None = None
    firmware: RegisterSpec | None = None
    device_type: RegisterSpec | None = None
    device_sub_type: RegisterSpec | None = None
    role_codes: Mapping[int, DeviceRole] = field(
        default_factory=lambda: MappingProxyType({})
    )
    default_role: DeviceRole | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "role_codes", MappingProxyType(dict(self.role_codes)))


@dataclass(frozen=True, slots=True)
class RegisterDefinition:
    """One physical register and the semantic field it supplies.

    ``write`` is present only when that same register is writable.  ``identity_only``
    definitions are read for classification but never become snapshot fields.
    Keeping labels and write limits next to the address lets a subtype replace
    the whole definition instead of only a field name.
    """

    name: str
    spec: RegisterSpec
    labels: Mapping[int, str] = field(default_factory=lambda: MappingProxyType({}))
    write: WriteSpec | None = None
    identity_only: bool = False

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ModbusProfileError("register definition needs a field name")
        object.__setattr__(self, "labels", MappingProxyType(dict(self.labels)))
        if self.write is not None:
            if self.write.address != self.spec.address:
                raise ModbusProfileError(
                    f"write and read addresses differ for {self.name!r}"
                )
            if self.write.kind != self.spec.kind:
                raise ModbusProfileError(
                    f"write and read kinds differ for {self.name!r}"
                )


@dataclass(frozen=True, slots=True)
class IdentityFields:
    """Names of register definitions that provide identity values."""

    role: str | None = None
    serial: str | None = None
    model: str | None = None
    firmware: str | None = None
    device_type: str | None = None
    device_sub_type: str | None = None
    role_codes: Mapping[int, DeviceRole] = field(
        default_factory=lambda: MappingProxyType({})
    )
    default_role: DeviceRole | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "role_codes", MappingProxyType(dict(self.role_codes)))


@dataclass(frozen=True, slots=True)
class AlarmSpec:
    """Fault/alarm bit map and its verified labels."""

    register: RegisterSpec
    labels: Mapping[int, str] = field(default_factory=lambda: MappingProxyType({}))
    kind: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "labels", MappingProxyType(dict(self.labels)))


@dataclass(frozen=True, slots=True)
class EnergyBalance:
    """Signed combination of measured counters for a snapshot-only field.

    ``value = sum(add) - sum(subtract)``.  The value is ``None`` when any
    part is missing, so a balance never fills an unknown with a plausible
    number.
    """

    add: tuple[str, ...] = ()
    subtract: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "add", tuple(dict.fromkeys(self.add)))
        object.__setattr__(self, "subtract", tuple(dict.fromkeys(self.subtract)))


@dataclass(frozen=True, slots=True)
class ModbusProfile:
    """Complete, immutable description of one device family.

    ``sums`` derives an aggregate value (for example total PV power) from
    several declared fields of the same profile: the device reads each register
    separately and the snapshot carries both the parts and the sum.  A sum is
    absent only when none of its parts answered.  ``balances`` derives a value
    by energy conservation over measured counters (home consumption) and is
    absent when any part is missing.
    """

    profile_id: str
    verified: bool
    source: str
    fields: Mapping[str, RegisterSpec] = field(
        default_factory=lambda: MappingProxyType({})
    )
    labels: Mapping[str, Mapping[int, str]] = field(
        default_factory=lambda: MappingProxyType({})
    )
    identity: IdentitySpec = field(default_factory=IdentitySpec)
    alarms: AlarmSpec | None = None
    writes: Mapping[str, WriteSpec] = field(
        default_factory=lambda: MappingProxyType({})
    )
    sums: Mapping[str, tuple[str, ...]] = field(
        default_factory=lambda: MappingProxyType({})
    )
    balances: Mapping[str, EnergyBalance] = field(
        default_factory=lambda: MappingProxyType({})
    )
    register_space: RegisterSpace = "holding"
    read_blocks: tuple[tuple[int, int], ...] = ()
    max_gap: int = 0
    max_span: int = 125
    native_energy: bool = False
    supports_writes: bool = False
    model_prefixes: tuple[str, ...] = ()
    revision: int = 1

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "fields",
            MappingProxyType(dict(self.fields)),
        )
        object.__setattr__(
            self,
            "labels",
            MappingProxyType(
                {
                    key: MappingProxyType(dict(value))
                    for key, value in self.labels.items()
                }
            ),
        )
        object.__setattr__(self, "writes", MappingProxyType(dict(self.writes)))
        object.__setattr__(
            self,
            "sums",
            MappingProxyType(
                {name: tuple(dict.fromkeys(parts)) for name, parts in self.sums.items()}
            ),
        )
        object.__setattr__(self, "balances", MappingProxyType(dict(self.balances)))
        validate_profile(self)


@dataclass(frozen=True, slots=True)
class ProfileCapabilities:
    """Profile-specific part of :class:`DeviceCapabilities`."""

    native_energy: bool = False
    supports_writes: bool = False


def _word_count(spec: RegisterSpec) -> int:
    """Return the number of 16-bit words a register spec occupies."""
    if spec.kind in {"string", "serial_digits"}:
        return spec.length
    if spec.kind in {"u32", "s32", "f32"}:
        return 2
    return 1


def _fits_read_block(
    address: int, width: int, blocks: tuple[tuple[int, int], ...]
) -> bool:
    """Return True when a register span is fully covered by a declared block."""
    end = address + width - 1
    return any(low <= address and end <= high for low, high in blocks)


RegisterKey = tuple[str, int]


def _register_key(spec: RegisterSpec) -> RegisterKey:
    """Identify a physical register, including its address space."""
    return spec.space, spec.address


def _register_span(definition: RegisterDefinition) -> tuple[str, int, int]:
    width = _word_count(definition.spec)
    return (
        definition.spec.space,
        definition.spec.address,
        definition.spec.address + width - 1,
    )


def _spans_overlap(first: tuple[str, int, int], second: tuple[str, int, int]) -> bool:
    return first[0] == second[0] and first[1] <= second[2] and second[1] <= first[2]


@dataclass(frozen=True, slots=True)
class RegisterDefinitionSet:
    """Immutable register table indexed by physical address."""

    definitions: Mapping[RegisterKey, RegisterDefinition] = field(
        default_factory=lambda: MappingProxyType({})
    )
    read_blocks: tuple[tuple[int, int], ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "definitions", MappingProxyType(dict(self.definitions))
        )
        spans: list[tuple[str, int, int, RegisterKey]] = []
        names: set[str] = set()
        for key, definition in self.definitions.items():
            if key != _register_key(definition.spec):
                raise ModbusProfileError(
                    f"register key {key!r} does not match {definition.name!r}"
                )
            if definition.name in names:
                raise ModbusProfileError(
                    f"register field {definition.name!r} is declared twice"
                )
            names.add(definition.name)
            span = _register_span(definition)
            for other_space, low, high, other_key in spans:
                if _spans_overlap(span, (other_space, low, high)):
                    raise ModbusProfileError(
                        f"registers {definition.name!r} and {other_key!r} overlap"
                    )
            spans.append((*span, key))

    def overlaid(self, overlay: RegisterDefinitionSet) -> RegisterDefinitionSet:
        """Apply a subtype table; its whole definition wins at a shared address."""
        merged = dict(self.definitions)
        for key, incoming in overlay.definitions.items():
            incoming_span = _register_span(incoming)
            for existing_key, existing in merged.items():
                if existing_key == key:
                    continue
                if _spans_overlap(incoming_span, _register_span(existing)):
                    raise ModbusProfileError(
                        f"subtype register {incoming.name!r} partially overlaps "
                        f"{existing.name!r}"
                    )
            merged[key] = incoming
        read_blocks = overlay.read_blocks or self.read_blocks
        if merged == self.definitions and read_blocks == self.read_blocks:
            return self
        return RegisterDefinitionSet(merged, read_blocks)


@dataclass(frozen=True, slots=True)
class RegisterCatalog:
    """Base tables keyed by major code and overlays keyed by (major, minor)."""

    major: Mapping[int, RegisterDefinitionSet] = field(
        default_factory=lambda: MappingProxyType({})
    )
    variants: Mapping[tuple[int, int], RegisterDefinitionSet] = field(
        default_factory=lambda: MappingProxyType({})
    )

    def __post_init__(self) -> None:
        object.__setattr__(self, "major", MappingProxyType(dict(self.major)))
        object.__setattr__(self, "variants", MappingProxyType(dict(self.variants)))

    def resolve(
        self, major: int | None, minor: int | None = None
    ) -> RegisterDefinitionSet:
        """Return the effective table for one concrete device class."""
        base = self.major.get(major) if major is not None else None
        if base is None:
            raise UnknownModbusDeviceClassError(
                f"no register table for device type {major!r}"
            )
        if minor is None:
            return base
        variant = self.variants.get((major, minor))
        if variant is None:
            return base
        return base.overlaid(variant)


@dataclass(frozen=True, slots=True)
class ProfileTemplate:
    """Non-register metadata shared by every variant of one profile."""

    profile_id: str
    verified: bool
    source: str
    major: int
    identity: IdentityFields = field(default_factory=IdentityFields)
    alarms: AlarmSpec | None = None
    sums: Mapping[str, tuple[str, ...]] = field(
        default_factory=lambda: MappingProxyType({})
    )
    balances: Mapping[str, EnergyBalance] = field(
        default_factory=lambda: MappingProxyType({})
    )
    register_space: RegisterSpace = "holding"
    max_gap: int = 0
    max_span: int = 125
    native_energy: bool = False
    supports_writes: bool = False
    model_prefixes: tuple[str, ...] = ()
    revision: int = 1

    def __post_init__(self) -> None:
        if self.major < 0:
            raise ModbusProfileError("device major code must not be negative")
        object.__setattr__(
            self,
            "sums",
            MappingProxyType(
                {name: tuple(dict.fromkeys(parts)) for name, parts in self.sums.items()}
            ),
        )
        object.__setattr__(self, "balances", MappingProxyType(dict(self.balances)))
        object.__setattr__(self, "model_prefixes", tuple(self.model_prefixes))


@dataclass(slots=True)
class ModbusProfileRegistry:
    """Build immutable profiles from a template plus a resolved register table."""

    templates: Mapping[str, ProfileTemplate] = field(
        default_factory=lambda: MappingProxyType({})
    )
    catalog: RegisterCatalog = field(default_factory=RegisterCatalog)
    _cache: dict[tuple[str, int | None, int | None], ModbusProfile] = field(
        default_factory=dict, repr=False
    )

    def profile(
        self,
        profile_id: str | None,
        *,
        major: int | None = None,
        minor: int | None = None,
    ) -> ModbusProfile:
        key = str(profile_id or "").strip()
        template = self.templates.get(key)
        if template is None:
            raise UnsupportedModbusProfileError(f"unsupported Modbus profile: {key!r}")
        effective_major = template.major if major is None else major
        if effective_major != template.major:
            raise UnknownModbusDeviceClassError(
                f"device type {effective_major:#x} does not match profile {key!r}"
            )
        cache_key = (key, effective_major, minor)
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        resolved = self.catalog.resolve(effective_major, minor)
        by_name = {
            definition.name: definition for definition in resolved.definitions.values()
        }

        def spec_for(name: str | None) -> RegisterSpec | None:
            if name is None:
                return None
            definition = by_name.get(name)
            if definition is None:
                raise ModbusProfileError(
                    f"profile {key!r} references undeclared register {name!r}"
                )
            return definition.spec

        identity = IdentitySpec(
            role=spec_for(template.identity.role),
            serial=spec_for(template.identity.serial),
            model=spec_for(template.identity.model),
            firmware=spec_for(template.identity.firmware),
            device_type=spec_for(template.identity.device_type),
            device_sub_type=spec_for(template.identity.device_sub_type),
            role_codes=template.identity.role_codes,
            default_role=template.identity.default_role,
        )
        payload = {
            name: definition
            for name, definition in by_name.items()
            if not definition.identity_only
        }
        profile = ModbusProfile(
            profile_id=key,
            verified=template.verified,
            source=template.source,
            fields={name: definition.spec for name, definition in payload.items()},
            labels={
                name: definition.labels
                for name, definition in payload.items()
                if definition.labels
            },
            identity=identity,
            alarms=template.alarms,
            writes={
                name: definition.write
                for name, definition in payload.items()
                if definition.write is not None
            },
            sums=template.sums,
            balances=template.balances,
            register_space=template.register_space,
            read_blocks=resolved.read_blocks,
            max_gap=template.max_gap,
            max_span=template.max_span,
            native_energy=template.native_energy,
            supports_writes=template.supports_writes,
            model_prefixes=template.model_prefixes,
            revision=template.revision,
        )
        self._cache[cache_key] = profile
        return profile


def register_definitions(
    fields: Mapping[str, RegisterSpec],
    labels: Mapping[str, Mapping[int, str]] | None = None,
    writes: Mapping[str, WriteSpec] | None = None,
    *,
    extra: Iterable[RegisterDefinition] = (),
) -> Mapping[RegisterKey, RegisterDefinition]:
    """Convert semantic mappings into an address-indexed register table."""
    result: dict[RegisterKey, RegisterDefinition] = {}
    label_map = labels or MappingProxyType({})
    write_map = writes or MappingProxyType({})
    for name, spec in fields.items():
        definition = RegisterDefinition(
            name=name,
            spec=spec,
            labels=label_map.get(name, MappingProxyType({})),
            write=write_map.get(name),
        )
        key = _register_key(definition.spec)
        if key in result:
            raise ModbusProfileError(f"register address {key[1]:#x} is declared twice")
        result[key] = definition
    for definition in extra:
        key = _register_key(definition.spec)
        if key in result:
            raise ModbusProfileError(f"register address {key[1]:#x} is declared twice")
        result[key] = definition
    return MappingProxyType(result)


def validate_profile(profile: ModbusProfile) -> None:
    """Reject layouts that could read the wrong space or write unverified data."""
    if not profile.profile_id.strip():
        raise ModbusProfileError("profile_id must not be empty")
    if not profile.source.strip():
        raise ModbusProfileError("profile source must name the register-map evidence")
    if profile.max_gap < 0 or not 1 <= profile.max_span <= 125:
        raise ModbusProfileError("invalid read-block planning limits")
    for target, parts in profile.sums.items():
        if not target.strip():
            raise ModbusProfileError("sum name must not be empty")
        if target in profile.fields:
            raise ModbusProfileError(
                f"sum {target!r} collides with a register field of the same name"
            )
        if not parts:
            raise ModbusProfileError(f"sum {target!r} needs at least one source")
        if target in parts:
            raise ModbusProfileError(f"sum {target!r} lists itself as a source")
        unknown = [part for part in parts if part not in profile.fields]
        if unknown:
            raise ModbusProfileError(
                f"sum {target!r} references undeclared fields: {', '.join(unknown)}"
            )
    derived = set(profile.fields) | set(profile.sums)
    for target, balance in profile.balances.items():
        if not target.strip():
            raise ModbusProfileError("balance name must not be empty")
        if target in profile.fields or target in profile.sums:
            raise ModbusProfileError(
                f"balance {target!r} collides with a declared field or sum"
            )
        parts = balance.add + balance.subtract
        if not parts:
            raise ModbusProfileError(f"balance {target!r} needs at least one source")
        if target in parts:
            raise ModbusProfileError(f"balance {target!r} lists itself as a source")
        unknown = [part for part in parts if part not in derived]
        if unknown:
            raise ModbusProfileError(
                f"balance {target!r} references undeclared fields: {', '.join(unknown)}"
            )
    available = derived | set(profile.balances)
    if profile.native_energy:
        required = ENERGY_DAY_FIELDS
        missing = [name for name in required if name not in available]
        if missing:
            raise ModbusProfileError(
                f"native energy needs fields: {', '.join(missing)}"
            )
    if profile.supports_writes:
        if profile.identity.default_role is not None and not is_writable_role(
            profile.identity.default_role
        ):
            raise ModbusProfileError(
                f"default write role must be one of {sorted(WRITABLE_ROLES)}"
            )
        if profile.identity.role is None:
            if profile.identity.default_role is None:
                raise ModbusProfileError(
                    "writes need a verified role register and codes"
                )
        elif not profile.identity.role_codes:
            raise ModbusProfileError("writes need a verified role register and codes")
        if not profile.writes:
            raise ModbusProfileError("writable profile needs at least one write spec")
    for low, high in profile.read_blocks:
        if low < 0 or high < low or high - low + 1 > profile.max_span:
            raise ModbusProfileError(f"invalid read block {low}-{high}")
    if profile.read_blocks:
        register_specs: list[tuple[str, RegisterSpec]] = list(profile.fields.items())
        for label, spec in (
            ("identity role", profile.identity.role),
            ("identity serial", profile.identity.serial),
            ("identity model", profile.identity.model),
            ("identity firmware", profile.identity.firmware),
            ("identity device type", profile.identity.device_type),
            ("identity device subtype", profile.identity.device_sub_type),
        ):
            if spec is not None:
                register_specs.append((label, spec))
        if profile.alarms is not None:
            register_specs.append(("alarms", profile.alarms.register))
        for name, spec in register_specs:
            if spec.kind in {"coil", "discrete"}:
                continue
            if not _fits_read_block(
                spec.address, _word_count(spec), profile.read_blocks
            ):
                raise ModbusProfileError(
                    f"field {name!r} at {spec.address} is outside read_blocks"
                )
        for name, spec in profile.writes.items():
            if spec.kind in {"coil", "discrete"}:
                continue
            width = 2 if spec.kind in {"u32", "s32", "f32"} else 1
            if not _fits_read_block(spec.address, width, profile.read_blocks):
                raise ModbusProfileError(
                    f"write {name!r} at {spec.address} is outside read_blocks"
                )
    for name, spec in profile.fields.items():
        if not name.strip():
            raise ModbusProfileError("field name must not be empty")
        if spec.space != profile.register_space and spec.kind not in {
            "coil",
            "discrete",
        }:
            raise ModbusProfileError(
                f"field {name!r} reads {spec.space!r}, profile reads "
                f"{profile.register_space!r}"
            )


def role_from_code(profile: ModbusProfile, code: int | None) -> DeviceRole:
    """Translate a verified identity-register code; unknown stays unknown."""
    if code is None or not isinstance(code, int):
        return "unknown"
    return profile.identity.role_codes.get(code, "unknown")


def is_writable_role(role: DeviceRole) -> bool:
    """Return True only for roles explicitly allowed to write."""
    return role in WRITABLE_ROLES


def encode_write_value(profile: ModbusProfile, key: str, value: object) -> int | bool:
    """Validate a user value against the profile and return the raw wire value."""
    spec = profile.writes.get(key)
    if spec is None:
        raise ModbusProfileError(f"field {key!r} is not writable in this profile")
    if spec.labels:
        if isinstance(value, str):
            text = value.strip()
            for code, label in spec.labels.items():
                if text == label or text == str(code):
                    return int(code)
            raise ModbusProfileError(f"unknown label {value!r} for {key!r}")
        try:
            code = int(value)  # type: ignore[arg-type]
        except (TypeError, ValueError) as err:
            raise ModbusProfileError(f"invalid label value for {key!r}") from err
        if code not in spec.labels:
            raise ModbusProfileError(f"unknown label code {code} for {key!r}")
        return code
    if spec.kind == "coil":
        if isinstance(value, bool):
            return value
        if isinstance(value, int) and value in (0, 1):
            return bool(value)
        raise ModbusProfileError(f"coil {key!r} needs a boolean value")
    if isinstance(value, bool):
        raise ModbusProfileError(f"field {key!r} needs a number, not a boolean")
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError) as err:
        raise ModbusProfileError(f"invalid number for {key!r}") from err
    if not math.isfinite(number):
        raise ModbusProfileError(f"invalid number for {key!r}")
    if spec.minimum is not None and number < spec.minimum:
        raise ModbusProfileError(f"{key!r} is below {spec.minimum}")
    if spec.maximum is not None and number > spec.maximum:
        raise ModbusProfileError(f"{key!r} is above {spec.maximum}")
    raw = round((number - spec.offset) / spec.scale)
    if not 0 <= raw <= 0xFFFF:
        raise ModbusProfileError(f"{key!r} scales outside one register")
    return raw


def encode_current_value(
    profile: ModbusProfile, key: str, current: object
) -> int | bool | None:
    """Convert a decoded read-back value to the same raw form as the write."""
    if current is None:
        return None
    spec = profile.writes.get(key)
    if spec is None:
        return None
    if spec.kind == "coil":
        return encode_write_value(profile, key, current)
    if spec.labels:
        if isinstance(current, bool):
            return None
        if isinstance(current, str):
            text = current.strip()
            for code, label in spec.labels.items():
                if text == label:
                    return int(code)
            try:
                return int(text)
            except ValueError:
                return None
        try:
            return int(current)  # type: ignore[arg-type]
        except (TypeError, ValueError, OverflowError):
            return None
    try:
        number = float(current)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return round((number - spec.offset) / spec.scale)


# --- SIMULATED sample, for tests only ---------------------------------------
# Every address below is invented for the unit tests.  The production map is
# ``docs/MODBUS_REGISTER_MAP.md`` (IVGM8K); this sample stays out of
# VERIFIED_PROFILES.

_SIMULATED_ROLE_CODES: Mapping[int, DeviceRole] = MappingProxyType(
    {0: "standalone", 1: "slave", 2: "master"}
)
_SIMULATED_MODE_LABELS: Mapping[int, str] = MappingProxyType(
    {0: "Self-use", 1: "Charge", 2: "Discharge"}
)
_SIMULATED_DEVICE_LABELS: Mapping[str, Mapping[int, str]] = MappingProxyType(
    {
        "work_mode": _SIMULATED_MODE_LABELS,
        "operated_mode": _SIMULATED_MODE_LABELS,
    }
)

_SIMULATED_FIELDS: Mapping[str, RegisterSpec] = MappingProxyType(
    {
        "solar_power_w": RegisterSpec(100, "u16", scale=1000, nan=0xFFFF, unit="W"),
        "battery_power_w": RegisterSpec(101, "s16", scale=1000, nan=0x8000, unit="W"),
        "battery_soc": RegisterSpec(102, "u16", nan=0xFFFF, unit="%"),
        "grid_power_w": RegisterSpec(103, "s16", scale=1000, nan=0x8000, unit="W"),
        "grid_import_power_w": RegisterSpec(
            104, "u16", scale=1000, nan=0xFFFF, unit="W"
        ),
        "grid_export_power_w": RegisterSpec(
            105, "u16", scale=1000, nan=0xFFFF, unit="W"
        ),
        "home_power_w": RegisterSpec(106, "u16", scale=1000, nan=0xFFFF, unit="W"),
        "heat_sink_temp_c": RegisterSpec(110, "s16", scale=0.1, nan=0x8000, unit="°C"),
        "ambient_temp_c": RegisterSpec(111, "s16", scale=0.1, nan=0x8000, unit="°C"),
        "work_mode": RegisterSpec(120, "u16", nan=0xFFFF),
        "last_reported": RegisterSpec(121, "u32", nan=0xFFFFFFFF),
        "operated_mode": RegisterSpec(200, "u16", nan=0xFFFF),
        "grid_auto_start_charge_soc": RegisterSpec(201, "u16", nan=0xFFFF),
        "grid_auto_stop_charge_soc": RegisterSpec(202, "u16", nan=0xFFFF),
        "battery_discharge_enable": RegisterSpec(203, "coil", space="coil"),
        "_role_code": RegisterSpec(204, "u16", nan=0xFFFF),
    }
)

_SIMULATED_WRITES: Mapping[str, WriteSpec] = MappingProxyType(
    {
        "operated_mode": WriteSpec(200, labels=_SIMULATED_MODE_LABELS),
        "grid_auto_start_charge_soc": WriteSpec(201, minimum=0, maximum=100),
        "grid_auto_stop_charge_soc": WriteSpec(202, minimum=0, maximum=100),
        "battery_discharge_enable": WriteSpec(203, kind="coil"),
    }
)

SIMULATED_TREX_PROFILE: Final = ModbusProfile(
    profile_id="trex_ivgm_v1_simulated",
    verified=False,
    source="docs/MODBUS_REGISTER_MAP.md (SIMULATED; tests only)",
    fields=_SIMULATED_FIELDS,
    labels=_SIMULATED_DEVICE_LABELS,
    identity=IdentitySpec(
        role=_SIMULATED_FIELDS["_role_code"],
        serial=RegisterSpec(205, "string", length=16),
        model=RegisterSpec(221, "string", length=8),
        firmware=RegisterSpec(229, "string", length=8),
        role_codes=_SIMULATED_ROLE_CODES,
    ),
    writes=_SIMULATED_WRITES,
    read_blocks=((100, 106), (110, 111), (120, 122), (200, 204), (205, 236)),
    supports_writes=False,
    model_prefixes=("T-REX",),
)

# --- VERIFIED: Felicity IVGM8K ---------------------------------------------
# Addresses, widths and units come from the vendor register protocol document
# ("FLS INVERTER Communication Protocol RS485 20230328(5)_IVGM8K(1).pdf",
# sections 3.1 and 3.2) and match the customer's field mapping sheet
# ("Fsolar_HA_市场需求字段映射 V6.04", IVGM8K tab).
#
# That document marks the PV3/PV4 power and total-energy registers, the second
# battery and the C-phase grid/load registers as "8K donot support".  A single
# refused address fails its whole read block (``ReadPlan.execute``), so this
# profile only declares the registers the 8K actually serves.  Power registers
# are plain watts (the 50K document's 0.1 kW scaling does not apply to the 8K);
# SOC and every energy counter use a tenth.
#
# The customer's field mapping V6.04 lists five energy counters (PV1/PV2
# totals, grid import, grid export, battery charge, battery discharge); the
# customer confirmed on 2026-12-15 that household consumption is the
# ``HomeLoad Total Cost Energy`` counter at 0x11AF/0x11B0 (u32, 0.1 kWh), so
# it is read as a sixth register instead of derived from the others.  The
# backup-load counter 0x11A9/0x11AA (E-07) stays excluded: devices following
# the mapping sheet refuse addresses in that range.

# Customer mapping sheet V6.04: charge-control settings. The mapping gives
# the addresses, scales, units and numeric ranges; MODBUS_REGISTER_MAP.md §5
# records the write table. The IVGM8K protocol document exposes no parallel
# role register, so a directly connected local unit uses the verified
# single-unit role ``standalone`` instead of guessing from an absent register.
_IVGM8K_WRITES: Mapping[str, WriteSpec] = MappingProxyType(
    {
        "operated_mode": WriteSpec(
            0x2144,
            minimum=0,
            maximum=52,
            labels=OPERATED_MODE_LABELS,
        ),
        "grid_auto_start_charge_soc": WriteSpec(0x2120, minimum=0, maximum=100),
        "grid_auto_exit_charge_soc": WriteSpec(0x2121, minimum=0, maximum=100),
        "gen_auto_start_charge_soc": WriteSpec(0x2122, minimum=0, maximum=100),
        "gen_auto_exit_charge_soc": WriteSpec(0x2123, minimum=0, maximum=100),
        "battery_max_charged_current": WriteSpec(
            0x2117, minimum=0, maximum=190, scale=0.1
        ),
        "battery_max_discharge_current": WriteSpec(
            0x2118, minimum=0, maximum=190, scale=0.1
        ),
    }
)

_IVGM8K_LABELS: Mapping[str, Mapping[int, str]] = MappingProxyType(
    {
        "operated_mode": OPERATED_MODE_LABELS,
        # Same vendor running-state enum the history endpoint uses; without
        # this entry a TCP poll showed the raw register code instead of e.g.
        # "Off-Grid". Unknown codes still stay visible as their raw number.
        "work_mode": WORK_MODE_LABELS,
    }
)

_IVGM8K_FIELDS: Mapping[str, RegisterSpec] = MappingProxyType(
    {
        "work_mode": RegisterSpec(0x1100, "u16"),
        # Collector serial: 16 registers, two ASCII digits per word, NUL padded.
        "collector_sn": RegisterSpec(0x5104, "string", length=16),
        "battery_max_charged_current": RegisterSpec(0x2117, "u16", scale=0.1, unit="A"),
        "battery_max_discharge_current": RegisterSpec(
            0x2118, "u16", scale=0.1, unit="A"
        ),
        "grid_auto_start_charge_soc": RegisterSpec(0x2120, "u16", unit="%"),
        "grid_auto_exit_charge_soc": RegisterSpec(0x2121, "u16", unit="%"),
        "gen_auto_start_charge_soc": RegisterSpec(0x2122, "u16", unit="%"),
        "gen_auto_exit_charge_soc": RegisterSpec(0x2123, "u16", unit="%"),
        "operated_mode": RegisterSpec(0x2144, "u16"),
        # Alarm and fault bit fields; the code is the lowest set bit + 1,
        # counted across the words in address order (customer 2026-12-15).
        "warning_word_0": RegisterSpec(0x110B, "u16"),
        "warning_word_1": RegisterSpec(0x110C, "u16"),
        "warning_word_2": RegisterSpec(0x110D, "u16"),
        "warning_word_3": RegisterSpec(0x110E, "u16"),
        "warning_word_4": RegisterSpec(0x110F, "u16"),
        "warning_word_5": RegisterSpec(0x1110, "u16"),
        "fault_word_0": RegisterSpec(0x1112, "u16"),
        "fault_word_1": RegisterSpec(0x1113, "u16"),
        "fault_word_2": RegisterSpec(0x1114, "u16"),
        "fault_word_3": RegisterSpec(0x1115, "u16"),
        "fault_word_4": RegisterSpec(0x1116, "u16"),
        "fault_word_5": RegisterSpec(0x1117, "u16"),
        "pv1_power_w": RegisterSpec(0x1128, "s16", unit="W"),
        "pv2_power_w": RegisterSpec(0x1129, "s16", unit="W"),
        "battery_power_w": RegisterSpec(0x1131, "s16", unit="W"),
        "battery_soc": RegisterSpec(0x1138, "u16", scale=0.1, unit="%"),
        "battery_soc_2": RegisterSpec(0x113B, "u16", scale=0.1, unit="%"),
        # Customer 2026-12-15: two heat-sink probes and ambient temperature.
        "heat_sink_temp_a": RegisterSpec(0x1144, "s16", unit="\u00b0C"),
        "heat_sink_temp_b": RegisterSpec(0x1145, "s16", unit="\u00b0C"),
        "ambient_temp_c": RegisterSpec(0x1146, "s16", unit="\u00b0C"),
        "grid_a_power_w": RegisterSpec(0x1173, "s16", unit="W"),
        "grid_b_power_w": RegisterSpec(0x1174, "s16", unit="W"),
        "grid_c_power_w": RegisterSpec(0x1175, "s16", unit="W"),
        # Customer 2026-12-15: three-phase household load (scale 10^0 W).
        "home_a_power_w": RegisterSpec(0x1120, "s16", unit="W"),
        "home_b_power_w": RegisterSpec(0x1121, "s16", unit="W"),
        "home_c_power_w": RegisterSpec(0x1122, "s16", unit="W"),
        "pv1_energy_kwh": RegisterSpec(0x1195, "u32", scale=0.1, unit="kWh"),
        "pv2_energy_kwh": RegisterSpec(0x1197, "u32", scale=0.1, unit="kWh"),
        # Legacy lifetime counters, kept for reference; the snapshot uses the
        # day/month counters below.
        "battery_charge_total_energy_kwh": RegisterSpec(
            0x119D, "u32", scale=0.1, unit="kWh"
        ),
        "battery_discharge_total_energy_kwh": RegisterSpec(
            0x119F, "u32", scale=0.1, unit="kWh"
        ),
        "grid_import_total_energy_kwh": RegisterSpec(
            0x11A5, "u32", scale=0.1, unit="kWh"
        ),
        "grid_export_total_energy_kwh": RegisterSpec(
            0x11A7, "u32", scale=0.1, unit="kWh"
        ),
        # Customer 2026-12-15: HomeLoad Total Cost Energy (u32, 0.1 kWh).
        "home_total_energy_kwh": RegisterSpec(0x11AF, "u32", scale=0.1, unit="kWh"),
        # Day and month energy counters (customer mapping sheet V1.1,
        # 2026-12-29, scale 0.1 kWh).  Day values are u16; month values are
        # u32 (H/L word pair, big endian).  PV3/PV4 stay 0 on two-string units.
        "pv1_day_gen_kwh": RegisterSpec(0x11B1, "u16", scale=0.1, unit="kWh"),
        "pv1_month_gen_kwh": RegisterSpec(0x11B2, "u32", scale=0.1, unit="kWh"),
        "pv2_day_gen_kwh": RegisterSpec(0x11B6, "u16", scale=0.1, unit="kWh"),
        "pv2_month_gen_kwh": RegisterSpec(0x11B7, "u32", scale=0.1, unit="kWh"),
        "pv3_day_gen_kwh": RegisterSpec(0x11BB, "u16", scale=0.1, unit="kWh"),
        "pv3_month_gen_kwh": RegisterSpec(0x11BC, "u32", scale=0.1, unit="kWh"),
        "pv4_day_gen_kwh": RegisterSpec(0x11C0, "u16", scale=0.1, unit="kWh"),
        "pv4_month_gen_kwh": RegisterSpec(0x11C1, "u32", scale=0.1, unit="kWh"),
        "bat1_charge_day_kwh": RegisterSpec(0x11C7, "u16", scale=0.1, unit="kWh"),
        "bat1_charge_month_kwh": RegisterSpec(0x11C8, "u32", scale=0.1, unit="kWh"),
        "bat1_discharge_day_kwh": RegisterSpec(0x11CC, "u16", scale=0.1, unit="kWh"),
        "bat1_discharge_month_kwh": RegisterSpec(0x11CD, "u32", scale=0.1, unit="kWh"),
        "grid_import_day_kwh": RegisterSpec(0x11DB, "u16", scale=0.1, unit="kWh"),
        "grid_import_month_kwh": RegisterSpec(0x11DC, "u32", scale=0.1, unit="kWh"),
        "grid_export_day_kwh": RegisterSpec(0x11E0, "u16", scale=0.1, unit="kWh"),
        "grid_export_month_kwh": RegisterSpec(0x11E1, "u32", scale=0.1, unit="kWh"),
        # Customer 2026-12-28: eAnaHomeLoadDayCostEnergy corresponds to the
        # portal's "Home Load" and the cloud gridTiedEnergy channel.  V1.1
        # gives the month counter at 0x11F5/0x11F6 (u32, high word first);
        # some IVGM6K firmware returns a corrupt high word (0x11F5=3208 with
        # low word 34765 -> 21,027,425 kWh), so to_snapshot() rejects
        # implausible values and the tracker falls back to summing day totals.
        "home_load_day_kwh": RegisterSpec(0x11F4, "u16", scale=0.1, unit="kWh"),
        "home_load_month_kwh": RegisterSpec(0x11F5, "u32", scale=0.1, unit="kWh"),
        # Customer 2026-12-15: cloud firmwareVersion/fwVersion map here.
        "firmware_version": RegisterSpec(0xF80B, "u16"),
        "fw_version": RegisterSpec(0xF80C, "u16"),  # fallback to firmwareVersion
    }
)

_IVGM8K_SUMS: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "solar_power_w": ("pv1_power_w", "pv2_power_w"),
        "grid_power_w": ("grid_a_power_w", "grid_b_power_w", "grid_c_power_w"),
        "home_power_w": ("home_a_power_w", "home_b_power_w", "home_c_power_w"),
        "solar_energy_kwh": (
            "pv1_day_gen_kwh",
            "pv2_day_gen_kwh",
            "pv3_day_gen_kwh",
            "pv4_day_gen_kwh",
        ),
        "solar_energy_month_kwh": (
            "pv1_month_gen_kwh",
            "pv2_month_gen_kwh",
            "pv3_month_gen_kwh",
            "pv4_month_gen_kwh",
        ),
        "grid_import_energy_kwh": ("grid_import_day_kwh",),
        "grid_import_energy_month_kwh": ("grid_import_month_kwh",),
        "grid_export_energy_kwh": ("grid_export_day_kwh",),
        "grid_export_energy_month_kwh": ("grid_export_month_kwh",),
        "battery_charge_energy_kwh": ("bat1_charge_day_kwh",),
        "battery_charge_energy_month_kwh": ("bat1_charge_month_kwh",),
        "battery_discharge_energy_kwh": ("bat1_discharge_day_kwh",),
        "battery_discharge_energy_month_kwh": ("bat1_discharge_month_kwh",),
        "home_energy_kwh": ("home_load_day_kwh",),
        "home_energy_month_kwh": ("home_load_month_kwh",),
    }
)

IVGM8K_PROFILE_ID: Final = "ivgm8k_v1"

# The major table holds every verified IVGM8K register, including its identity
# registers.  A future subtype only declares the definitions that differ; the
# registry replaces the parent definition at the same physical address.
_IVGM8K_DEFINITIONS = register_definitions(
    _IVGM8K_FIELDS,
    _IVGM8K_LABELS,
    _IVGM8K_WRITES,
    extra=(
        RegisterDefinition(
            "_device_type_id",
            RegisterSpec(DEVICE_TYPE_REGISTER, "u16"),
            identity_only=True,
        ),
        RegisterDefinition(
            "_device_sub_type_id",
            RegisterSpec(DEVICE_SUB_TYPE_REGISTER, "u16"),
            identity_only=True,
        ),
        RegisterDefinition(
            "_device_serial",
            RegisterSpec(0xF804, "serial_digits", length=6),
            identity_only=True,
        ),
    ),
)

_IVGM8K_BASE_READ_BLOCKS: tuple[tuple[int, int], ...] = (
    (0x1100, 0x1100),
    (0x110B, 0x1117),
    (0x1128, 0x1129),
    (0x1131, 0x1131),
    (0x1138, 0x1138),
    (0x113B, 0x113B),
    (0x1144, 0x1146),
    (0x1173, 0x1175),
    (0x1120, 0x1122),
    (0x1195, 0x1198),
    (0x119D, 0x11A0),
    (0x11A5, 0x11A8),
    (0x11AF, 0x11B0),
    (0x2117, 0x2118),
    (0x2120, 0x2123),
    (0x2144, 0x2144),
    (0x5104, 0x5113),
    (0xF800, 0xF801),
    (0xF804, 0xF809),
    (0xF80B, 0xF80C),
)

# Day/month energy registers are served only by some IVGM8K gateways/firmware.
# Each channel gets its own optional block so one rejected range (e.g. PV3 on
# an 8 kW unit) does not hide the channels the device does serve.  The device
# probes these once and drops the rejected blocks before the first poll.
IVGM8K_OPTIONAL_ENERGY_BLOCKS: tuple[tuple[int, int], ...] = (
    (0x11B1, 0x11B3),  # PV1 day + month
    (0x11B6, 0x11B8),  # PV2 day + month
    (0x11BB, 0x11BD),  # PV3 day + month
    (0x11C0, 0x11C2),  # PV4 day + month
    (0x11C7, 0x11C7),  # battery 1 charge day
    (0x11C8, 0x11C9),  # battery 1 charge month
    (0x11CC, 0x11CC),  # battery 1 discharge day
    (0x11CD, 0x11CE),  # battery 1 discharge month
    (0x11DB, 0x11DD),  # grid import day + month
    (0x11E0, 0x11E2),  # grid export day + month
    (0x11F4, 0x11F4),  # Home Load day
    (0x11F5, 0x11F6),  # Home Load month
)

OPTIONAL_ENERGY_BLOCKS: Final[Mapping[str, tuple[tuple[int, int], ...]]] = (
    MappingProxyType({IVGM8K_PROFILE_ID: IVGM8K_OPTIONAL_ENERGY_BLOCKS})
)

# Day energy fields used to decide whether a device can supply native day
# counters at all; if none survive probing, the coordinator integrates power.
DAY_ENERGY_FIELDS: Final[frozenset[str]] = frozenset(
    {
        "pv1_day_gen_kwh",
        "pv2_day_gen_kwh",
        "pv3_day_gen_kwh",
        "pv4_day_gen_kwh",
        "bat1_charge_day_kwh",
        "bat1_discharge_day_kwh",
        "grid_import_day_kwh",
        "grid_export_day_kwh",
        "home_load_day_kwh",
    }
)

# Lifetime counters served by older IVGM8K firmware that rejects the day/month
# registers.  They feed the same snapshot channels as day deltas.
LEGACY_ENERGY_FIELDS: Final[Mapping[str, str]] = MappingProxyType(
    {
        "grid_import_kwh": "grid_import_total_energy_kwh",
        "grid_export_kwh": "grid_export_total_energy_kwh",
        "battery_charge_kwh": "battery_charge_total_energy_kwh",
        "battery_discharge_kwh": "battery_discharge_total_energy_kwh",
        "home_kwh": "home_total_energy_kwh",
    }
)

_IVGM8K_READ_BLOCKS: tuple[tuple[int, int], ...] = (
    _IVGM8K_BASE_READ_BLOCKS + IVGM8K_OPTIONAL_ENERGY_BLOCKS
)

_IVGM8K_TEMPLATE: Final = ProfileTemplate(
    profile_id=IVGM8K_PROFILE_ID,
    verified=True,
    source=(
        "FLS INVERTER Communication Protocol RS485 20230328 (IVGM8K) 3.1/3.2"
        " + customer mapping sheet Fsolar_HA V6.04 and HomeAssistant ModbusTCP"
        " protocol V1.1 (IVGM6K/8K/16K)"
    ),
    major=IVGM8K_DEVICE_TYPE,
    identity=IdentityFields(
        device_type="_device_type_id",
        device_sub_type="_device_sub_type_id",
        serial="_device_serial",
        firmware="firmware_version",
        default_role="standalone",
    ),
    sums=_IVGM8K_SUMS,
    native_energy=True,
    supports_writes=True,
    revision=15,
)

PROFILE_TEMPLATES: Final[Mapping[str, ProfileTemplate]] = MappingProxyType(
    {IVGM8K_PROFILE_ID: _IVGM8K_TEMPLATE}
)

REGISTER_CATALOG: Final = RegisterCatalog(
    major=MappingProxyType(
        {
            IVGM8K_DEVICE_TYPE: RegisterDefinitionSet(
                _IVGM8K_DEFINITIONS, _IVGM8K_READ_BLOCKS
            )
        }
    ),
    variants=MappingProxyType({}),
)

PROFILE_REGISTRY: Final = ModbusProfileRegistry(PROFILE_TEMPLATES, REGISTER_CATALOG)
IVGM8K_PROFILE: Final = PROFILE_REGISTRY.profile(IVGM8K_PROFILE_ID)

VERIFIED_PROFILES: Final[Mapping[str, ModbusProfile]] = MappingProxyType(
    {IVGM8K_PROFILE.profile_id: IVGM8K_PROFILE}
)
SIMULATED_PROFILES: Final[Mapping[str, ModbusProfile]] = MappingProxyType(
    {SIMULATED_TREX_PROFILE.profile_id: SIMULATED_TREX_PROFILE}
)


def get_profile(
    profile_id: str | None,
    *,
    allow_simulated: bool = False,
    device_type: int | None = None,
    device_sub_type: int | None = None,
) -> ModbusProfile:
    """Resolve a profile id, overlaying registers for one concrete device class.

    Old entries have no stored class registers and keep the verified base map.
    A stored major code must belong to the profile; a registered minor code
    replaces every register it defines at the same address.
    """
    key = str(profile_id or "").strip()
    if key in SIMULATED_PROFILES and allow_simulated:
        return SIMULATED_PROFILES[key]
    if key not in VERIFIED_PROFILES:
        raise UnsupportedModbusProfileError(f"unsupported Modbus profile: {key!r}")
    if device_type is None and device_sub_type is None:
        return VERIFIED_PROFILES[key]
    return PROFILE_REGISTRY.profile(key, major=device_type, minor=device_sub_type)


def _model_matches(profile: ModbusProfile, model: str | None) -> bool:
    prefixes = tuple(prefix.strip().lower() for prefix in profile.model_prefixes)
    observed = (model or "").strip().lower()
    return (
        not prefixes
        or not observed
        or any(observed.startswith(prefix) for prefix in prefixes)
    )


@dataclass(frozen=True, slots=True)
class ProfileTrialRead:
    """One successful trial read used to identify a profile."""

    profile_id: str
    model: str | None = None
    device_type: int | None = None
    device_sub_type: int | None = None


def match_profile_id_by_device_class(
    reads: Iterable[ProfileTrialRead],
) -> tuple[str | None, str]:
    """Pick a profile using the major/minor registers and the model fallback.

    A read that reports a device class no verified profile owns returns
    ``unsupported_class`` so the flow can say the device is unsupported rather
    than blaming an unverified register map.
    """
    matching: list[str] = []
    unsupported_class = False
    for read in reads:
        profile = VERIFIED_PROFILES.get(str(read.profile_id))
        if profile is None:
            continue
        if read.device_sub_type is not None and read.device_type is None:
            continue
        if read.device_type is not None:
            template = PROFILE_TEMPLATES.get(profile.profile_id)
            if template is None or read.device_type != template.major:
                unsupported_class = True
                continue
        if not _model_matches(profile, read.model):
            continue
        matching.append(profile.profile_id)
    if len(matching) == 1:
        return matching[0], "unique"
    if not matching:
        if unsupported_class:
            return None, "unsupported_class"
        return None, "mismatch" if reads else "none"
    return None, "ambiguous"


def match_profile_id(
    reads: Iterable[tuple[str, str | None]],
) -> tuple[str | None, str]:
    """Pick the one verified profile identified by its model prefix.

    Kept for callers that only have a model string; new TCP trial reads use
    :func:`match_profile_id_by_device_class` so the class registers decide.
    """
    matching: list[str] = []
    for profile_id, model in reads:
        profile = VERIFIED_PROFILES.get(str(profile_id))
        if profile is None:
            continue
        if _model_matches(profile, model):
            matching.append(profile.profile_id)
    if len(matching) == 1:
        return matching[0], "unique"
    if not matching:
        return None, "mismatch" if reads else "none"
    return None, "ambiguous"
