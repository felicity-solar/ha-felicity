"""Normalised model and parsers for the Felicity Open API.

The endpoint list is confirmed, and the three device endpoints carry real
sample bodies of 2026-11-11 (`devicePowerData`, `deviceDataBasic`,
`deviceSetting` read direction). The plant/history/energy payloads are still
modelled from the spec and the customer's API doc export. These parsers accept
the usual Java/Spring spellings (`plantId`, `plant_id`, `id`) and never invent
values — an unknown field stays ``None`` instead of becoming ``0``.

The Data Point & Cloud API Mapping Specification (2026-11-10) confirms the
field names and ranges; the customer answers of 2026-11-11 (two rounds) are
recorded in ``docs/OPEN_API_CONTRACT.md`` §1.4 and §1.5, remaining assumptions
in §1.3.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, tzinfo
from enum import IntEnum
from typing import Any, Final

from .parsing import clean_text as _clean_text
from .parsing import parse_datetime as _parse_datetime

# Status values used by the Felicity portal for a plant.
PLANT_STATUS_ONLINE = "online"
PLANT_STATUS_OFFLINE = "offline"
PLANT_STATUS_ERROR = "error"
PLANT_STATUS_UNKNOWN = "unknown"


# Device status values from the Data Point & Cloud API Mapping Specification
# (Phase 1 Baseline, 2026-11-10) for /openApi/data/deviceDataBasic/{deviceSn}.
# The customer confirmed on 2026-11-11 that the portal also sends the short
# codes FT (fault), NM (normal), AL (alarm), OL (offline) and NR (inventory);
# "fault" is a real fifth state that the spec list does not name.
class DeviceRole(IntEnum):
    """Role of a device inside its plant (customer answer 2026-11-12)."""

    STANDALONE = 0
    SLAVE = 1
    MASTER = 2


WARN_TYPE_FAULT: Final = "F"
WARN_TYPE_ALARM: Final = "W"

DEVICE_STATUS_NORMAL = "normal"
DEVICE_STATUS_ALARM = "alarm"
DEVICE_STATUS_OFFLINE = "offline"
DEVICE_STATUS_INVENTORY = "inventory"
DEVICE_STATUS_FAULT = "fault"

# Operating modes of /openApi/cmd/deviceSetting/{deviceSn} per the mapping
# specification (2026-11-10). There is no mode 3.
OPERATED_MODE_LABELS = {
    0: "Selling First",
    1: "Zero Export To Grid Port",
    2: "Zero Export To CT",
    4: "Selling First To CT",
}

# Aliases are checked in order; the first non-empty value wins.
_PLANT_ID_KEYS = ("plantId", "plantID", "plant_id", "id")
_PLANT_NAME_KEYS = ("plantName", "plant_name", "name", "alias")
_PLANT_STATUS_KEYS = ("status", "plantStatus", "state", "onlineStatus")
_PLANT_CAPACITY_KEYS = ("capacity", "capacityKwp", "capacityKWp", "installedCapacity")
_PLANT_OWNER_KEYS = ("owner", "ownerName", "customerName", "userName")
_PLANT_INSTALLED_KEYS = ("installationDate", "installDate", "createTime", "createdAt")
_PLANT_POWER_KEYS = ("pvPower", "pvPowerW", "power", "currentPower", "pvTotalPower")

_DEVICE_SN_KEYS = ("deviceSn", "deviceSN", "sn", "device_sn")
_DEVICE_MODEL_KEYS = ("deviceModel", "model", "productModel")
# ``deviceType`` is the family word (INV, BP, ...); ``typeCode`` is the numeric
# code the params endpoint expects (customer export 2026-11-09). They are
# separate fields — mixing them made the params lookup answer an empty list.
_DEVICE_TYPE_KEYS = ("deviceType", "type", "device_type")
_DEVICE_TYPE_CODE_KEYS = ("typeCode", "type_code")
_DEVICE_SUBTYPE_KEYS = ("subTypeCode", "subType", "subtypeCode")
_DEVICE_VERSION_KEYS = ("moduleVersion", "version", "firmwareVersion", "swVersion")
_DEVICE_ONLINE_KEYS = ("online", "isOnline")
_DEVICE_RATED_KEYS = ("ratedPower", "rated_power")
_DEVICE_COLLECTOR_KEYS = ("collectorSn", "collectorSN", "collector_sn")
_DEVICE_STATUS_KEYS = ("status", "deviceStatus", "state")

# Remote-control setting fields per the mapping specification (2026-11-10).
# The snake_case spellings are accepted as fallbacks; anything missing stays
# None instead of being invented.
_SETTING_MODE_KEYS = ("operatedMode", "operated_mode")
_SETTING_GRID_START_KEYS = ("gridAutoStartChargeSoc", "grid_auto_start_charge_soc")
_SETTING_GRID_EXIT_KEYS = ("gridAutoExitChargeSoc", "grid_auto_exit_charge_soc")
_SETTING_GEN_START_KEYS = ("genAutoStartChargeSoc", "gen_auto_start_charge_soc")
_SETTING_GEN_EXIT_KEYS = ("genAutoExitChargeSoc", "gen_auto_exit_charge_soc")
_SETTING_BATT_CHARGE_KEYS = ("batteryMaxChargedCurrent", "battery_max_charged_current")
_SOC_KEYS = ("emsSoc", "soc", "batterySoc", "battSoc", "btSOC", "btSOC2")
_SETTING_BATT_DISCHARGE_KEYS = (
    "batteryMaxDischargeCurrent",
    "battery_max_discharge_current",
)

_ONLINE_VALUES = {"online", "1", "true", "on"}

# The spec enumerates normal | alarm | offline | inventory; the synonyms cover
# the older 0/1 wording ("device_status: 0 = Offline, 1 = Online") and common
# portal spellings. Unknown values are kept lower-cased, never dropped.
# The short codes are customer-confirmed on 2026-11-11: FT = Fault, NM = Normal,
# AL = Alarm, OL = Offline, NR = Inventory. "ol"/"nm"/"al"/"nr"/"ft" are
# therefore exact, not guesses — a wrong direction here would flip online to
# offline.
_DEVICE_STATUS_ALIASES = {
    "normal": DEVICE_STATUS_NORMAL,
    "nm": DEVICE_STATUS_NORMAL,
    "ok": DEVICE_STATUS_NORMAL,
    "online": DEVICE_STATUS_NORMAL,
    "1": DEVICE_STATUS_NORMAL,
    "true": DEVICE_STATUS_NORMAL,
    "on": DEVICE_STATUS_NORMAL,
    "alarm": DEVICE_STATUS_ALARM,
    "al": DEVICE_STATUS_ALARM,
    "error": DEVICE_STATUS_ALARM,
    "fault": DEVICE_STATUS_FAULT,
    "ft": DEVICE_STATUS_FAULT,
    "offline": DEVICE_STATUS_OFFLINE,
    "off": DEVICE_STATUS_OFFLINE,
    "ol": DEVICE_STATUS_OFFLINE,
    "0": DEVICE_STATUS_OFFLINE,
    "false": DEVICE_STATUS_OFFLINE,
    "no": DEVICE_STATUS_OFFLINE,
    "inventory": DEVICE_STATUS_INVENTORY,
    "nr": DEVICE_STATUS_INVENTORY,
    "in stock": DEVICE_STATUS_INVENTORY,
}


def _first(mapping: Mapping[str, Any], keys: Sequence[str]) -> Any:
    """Return the first present, non-empty value for one of ``keys``."""
    for key in keys:
        if key in mapping:
            value = mapping[key]
            if value not in (None, "", [], {}):
                return value
    return None


_NUMBER_RE = re.compile(r"^[+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)$")


def _as_float(value: Any) -> float | None:
    """Parse a plain number.

    Unit-suffixed strings ("3.2 kW") are rejected on purpose: the payloads
    document watts (and kWp for ``ratedPower``) but a suffix in the value would
    have to be converted, and silently dropping it could turn kW into W. Such
    a value stays ``None`` instead. Non-finite results (an absurd integer or
    "1e999" style string) are rejected the same way.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        try:
            number = float(value)
        except OverflowError:
            # Absurdly large integers from a JSON body must not crash a poll.
            return None
        return number if math.isfinite(number) else None
    text = str(value).strip().replace(",", ".")
    if not _NUMBER_RE.match(text):
        return None
    number = float(text)
    return number if math.isfinite(number) else None


def _as_device_role(value: Any) -> DeviceRole | None:
    """Return the known role, or None when the value is not a role code."""
    raw = _as_int(value)
    try:
        return DeviceRole(raw) if raw is not None else None
    except ValueError:
        return None


def _as_int(value: Any) -> int | None:
    """Parse a plain integer (a mode code).

    Non-integral numbers and unit-suffixed strings stay ``None`` — a mode
    code must never be rounded into a different one.
    """
    number = _as_float(value)
    if number is None or not number.is_integer():
        return None
    return int(number)


def _as_bool(value: Any) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in _ONLINE_VALUES:
        return True
    if text in {"off", "offline", "ol", "0", "false", "no"}:
        return False
    return None


def _as_status(value: Any) -> str | None:
    """Map the portal wording onto the four plant states.

    The plant list uses the same short codes as the device endpoints
    (customer-confirmed 2026-11-11): NM online, OL offline, AL/FT error —
    the coarse plant enum has no separate fault state. NR (inventory) means
    the plant is not in operation, so it maps to unknown. `clean_text` is not
    used here on purpose: it treats "offline" as a placeholder, but for a
    plant status it is a real value.
    """
    if value is None or isinstance(value, bool):
        return None
    lowered = str(value).strip().lower()
    if not lowered:
        return None
    if lowered in {"online", "1", "true", "on", "nm"}:
        return PLANT_STATUS_ONLINE
    if lowered in {"off", "offline", "ol", "0", "false", "no"}:
        return PLANT_STATUS_OFFLINE
    if lowered in {"fault", "error", "alarm", "al", "ft"}:
        return PLANT_STATUS_ERROR
    if lowered in {"uncontrolled", "unknown", "n/a", "nr", "inventory"}:
        return PLANT_STATUS_UNKNOWN
    return lowered


def _as_device_status(value: Any) -> str | None:
    """Map the device status wording onto the known states.

    `clean_text` is not used here on purpose: it treats "offline" as a
    placeholder, but for a device status it is a real value.
    """
    if isinstance(value, bool):
        return DEVICE_STATUS_NORMAL if value else DEVICE_STATUS_OFFLINE
    if value is None:
        return None
    lowered = str(value).strip().lower()
    if not lowered:
        return None
    return _DEVICE_STATUS_ALIASES.get(lowered, lowered)


def _as_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    return _parse_datetime(value)


def _localized(value: datetime | None, tz: tzinfo | None) -> datetime | None:
    """Attach the plant zone to a timestamp the API sends without one."""
    if value is None or tz is None or value.tzinfo is not None:
        return value
    return value.replace(tzinfo=tz)


def _body(payload: Any) -> Mapping[str, Any]:
    """Return the innermost object of a Felicity/Deye style envelope."""
    if not isinstance(payload, Mapping):
        return {}
    data = payload.get("data")
    if isinstance(data, Mapping):
        return data
    if isinstance(data, list) and len(data) == 1 and isinstance(data[0], Mapping):
        return data[0]
    return payload


def _records(payload: Any) -> list[Mapping[str, Any]]:
    """Return the list of records out of the usual envelope shapes.

    Accepts both the already unwrapped body (`{"list": [...]}`) and the raw
    envelope (`{"code": 200, "data": {"list": [...]}}`).
    """
    if payload is None:
        return []
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, Mapping)]
    if isinstance(payload, Mapping):
        # "dataList" is the real outer key of plants/list and devices/list
        # (customer sample of 2026-11-11); the others are the documented and
        # older spellings.
        for key in (
            "data",
            "dataList",
            "list",
            "records",
            "rows",
            "plants",
            "devices",
        ):
            nested = payload.get(key)
            if isinstance(nested, list):
                return [item for item in nested if isinstance(item, Mapping)]
            if isinstance(nested, Mapping):
                inner = _records(nested)
                if inner:
                    return inner
        # A single object is also a valid answer for detail endpoints.
        if any(key in payload for key in _PLANT_ID_KEYS):
            return [payload]
    return []


# Running state of the device, as listed by the vendor documentation (T-REX
# 0-8, IVGM 0-6; the lower codes share their meaning). Since Felicity withdrew
# the legacy API (2026-12-08) this is the only source for ``work_mode``.
WORK_MODE_LABELS: Final[dict[int, str]] = {
    0: "Power On",
    1: "Standby",
    2: "Bypass",
    3: "Off-Grid",
    4: "Fault",
    5: "Line Mode",
    6: "PV Charge",
    7: "AC Charge",
    8: "Turn Off",
}


@dataclass(slots=True, frozen=True)
class DeviceTemps:
    """Newest history record of one device: temperatures, state and timestamp.

    ``deviceDataHistory`` returns a day of samples; only the latest record is
    used. All values are °C (vendor field table, 2026-11-12). ``work_mode`` and
    ``last_reported`` come from the same record — the vendor confirmed on
    2026-12-09 that ``dataList.workMode`` and ``dataList.deviceDataTime``
    (device local time) are the replacement for the withdrawn legacy fields.
    """

    device_sn: str | None = None
    heat_sink_c: float | None = None
    ambient_c: float | None = None
    last_reported: datetime | None = None
    work_mode: str | None = None


@dataclass(slots=True, frozen=True)
class DeviceEnergy:
    """One day of cumulative energy of a single device (``deviceDataEnergy``).

    Customer mapping of 2026-11-20:

    * solar = ``generateEnergy``
    * grid import = ``gridInput``
    * grid export = ``feedOutput``
    * battery charge = ``batCharEnergy``
    * battery discharge = ``batDisEnergy``

    ``bat2ChartEnergy``/``batDis2Energy`` stay unread: they can be ``null`` and
    the customer asked not to calculate them (2026-11-20).
    * home consumption = ``gridTiedEnergy``

    The values are the day's running totals, not deltas.
    """

    day: str | None = None
    solar_kwh: float | None = None
    grid_import_kwh: float | None = None
    grid_export_kwh: float | None = None
    battery_charge_kwh: float | None = None
    battery_discharge_kwh: float | None = None
    home_kwh: float | None = None
    # Optional running totals of the current month (native Modbus registers).
    solar_month_kwh: float | None = None
    grid_import_month_kwh: float | None = None
    grid_export_month_kwh: float | None = None
    battery_charge_month_kwh: float | None = None
    battery_discharge_month_kwh: float | None = None
    home_month_kwh: float | None = None
    # True when ``values`` are lifetime counters rather than day totals; the
    # tracker then derives the day/month deltas from persisted baselines.
    cumulative: bool = False

    @property
    def values(self) -> dict[str, float]:
        """Return the channels that carry a value, keyed like ``EnergyTotals``."""
        mapped = {
            "solar_kwh": self.solar_kwh,
            "grid_import_kwh": self.grid_import_kwh,
            "grid_export_kwh": self.grid_export_kwh,
            "battery_charge_kwh": self.battery_charge_kwh,
            "battery_discharge_kwh": self.battery_discharge_kwh,
            "home_kwh": self.home_kwh,
        }
        return {key: value for key, value in mapped.items() if value is not None}

    @property
    def month_values(self) -> dict[str, float]:
        """Return the month channels that carry a value, keyed like ``EnergyTotals``."""
        mapped = {
            "solar_month_kwh": self.solar_month_kwh,
            "grid_import_month_kwh": self.grid_import_month_kwh,
            "grid_export_month_kwh": self.grid_export_month_kwh,
            "battery_charge_month_kwh": self.battery_charge_month_kwh,
            "battery_discharge_month_kwh": self.battery_discharge_month_kwh,
            "home_month_kwh": self.home_month_kwh,
        }
        return {key: value for key, value in mapped.items() if value is not None}


@dataclass(slots=True, frozen=True)
class DeviceWarn:
    """One alarm or fault event of a device (``deviceDataWarn``).

    The endpoint already returns a readable text in ``warringName``, so no
    fault-code table is needed (customer answer 2026-11-12). ``kind`` is the
    raw ``warringType``: ``F`` fault, ``W`` alarm.
    """

    device_sn: str | None = None
    name: str | None = None
    kind: str | None = None
    code: str | None = None
    reported_at: datetime | None = None
    time_zone: str | None = None

    @property
    def is_fault(self) -> bool:
        """Return True for a fault (``warringType F``); ``W`` is an alarm."""
        return (self.kind or "").strip().upper() == WARN_TYPE_FAULT


@dataclass(slots=True, frozen=True)
class Plant:
    """One plant (Kraftwerk) of the account."""

    plant_id: str
    name: str
    status: str | None = None
    capacity_kwp: float | None = None
    owner: str | None = None
    installed_on: datetime | None = None
    pv_power_w: float | None = None
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False)


@dataclass(slots=True, frozen=True)
class PlantPower:
    """Real-time values of one plant."""

    plant_id: str | None = None
    pv_power_w: float | None = None
    grid_power_w: float | None = None
    ct_power_w: float | None = None
    battery_power_w: float | None = None
    battery_soc: float | None = None
    load_power_w: float | None = None
    last_reported: datetime | None = None
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False)


@dataclass(slots=True, frozen=True)
class PlantEnergy:
    """Energy counters of one plant.

    ``None`` means "the cloud did not report it" — never ``0``.
    """

    plant_id: str | None = None
    solar_today_kwh: float | None = None
    solar_month_kwh: float | None = None
    solar_year_kwh: float | None = None
    solar_total_kwh: float | None = None
    grid_import_today_kwh: float | None = None
    grid_export_today_kwh: float | None = None
    battery_charge_today_kwh: float | None = None
    battery_discharge_today_kwh: float | None = None
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False)


@dataclass(slots=True, frozen=True)
class OpenApiDevice:
    """One inverter or battery of a plant."""

    device_sn: str
    plant_id: str | None = None
    model: str | None = None
    device_type: str | None = None
    type_code: str | None = None
    sub_type_code: str | None = None
    firmware_version: str | None = None
    online: bool | None = None
    # Customer-confirmed on 2026-11-11: ``ratedPower`` is **kWp**, not watts
    # (the sample reads ``"16"`` for a 16 kW inverter). The suffix makes the
    # unit explicit; nothing exposes this field yet.
    rated_power_kwp: float | None = None
    collector_sn: str | None = None
    status: str | None = None
    # ``deviceRole`` from devices/list (customer sample 2026-11-12).
    role: DeviceRole | None = None
    alias: str | None = None
    plant_name: str | None = None
    # Plant time zone (``UTC+08:00``), used for local-time API queries.
    time_zone: str | None = None
    hardware_version: str | None = None
    master_version: str | None = None
    slave_version: str | None = None
    comm_version: str | None = None
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False)


@dataclass(slots=True, frozen=True)
class DevicePower:
    """Real-time power values of one device.

    From the Data Point & Cloud API Mapping Specification (2026-11-10),
    confirmed by the real sample body of 2026-11-11: all numbers arrive as
    strings in watts, ``no data`` is ``null`` (that body carries
    ``"emsSoc": null``), ``emsPower`` is signed (+ charge / - discharge),
    ``gridPower`` measures the **grid port** (+ import / - export) and
    ``ctPower`` is the CT reading (customer-confirmed on 2026-11-11:
    positive = import; when ``gridPower`` is ``0`` while ``ctPower`` carries a
    value, the CT reading replaces it - see :func:`resolve_grid_power`).
    ``meterPower`` is the household load. ``None`` means "the cloud did not
    report it" — never ``0``.
    """

    device_sn: str | None = None
    pv_power_w: float | None = None
    battery_soc: float | None = None
    battery_power_w: float | None = None
    grid_power_w: float | None = None
    ct_power_w: float | None = None
    load_power_w: float | None = None
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False)


@dataclass(slots=True, frozen=True)
class PlantTotals:
    """Live totals of a plant: the sum over all its inverters."""

    solar_power_w: float | None = None
    grid_power_w: float | None = None
    battery_power_w: float | None = None
    home_power_w: float | None = None
    battery_soc: float | None = None


def combine_plant_powers(
    powers: Sequence[DevicePower], *, master_sn: str | None = None
) -> PlantTotals:
    """Sum the live power of every inverter of a plant.

    Customer decision of 2026-11-23: the plant page sums the inverters. Solar
    and battery are physical sums; grid and house load are read from the master
    (``gridPower`` / ``meterPower``), because a site has one grid connection and
    one meter - summing them would count the same connection multiple times.
    """

    def _sum(getter: Callable[[DevicePower], float | None]) -> float | None:
        values = [value for power in powers if (value := getter(power)) is not None]
        return sum(values) if values else None

    def _from_master(getter: Callable[[DevicePower], float | None]) -> float | None:
        for power in powers:
            if power.device_sn == master_sn:
                value = getter(power)
                if value is not None:
                    return value
        for power in powers:
            value = getter(power)
            if value is not None:
                return value
        return None

    return PlantTotals(
        solar_power_w=_sum(lambda power: power.pv_power_w),
        grid_power_w=_from_master(lambda power: power.grid_power_w),
        battery_power_w=_sum(lambda power: power.battery_power_w),
        home_power_w=_from_master(lambda power: power.load_power_w),
        battery_soc=_from_master(lambda power: power.battery_soc),
    )


@dataclass(slots=True, frozen=True)
class DeviceSetting:
    """Current remote-control settings of one device — read-only view.

    From the Data Point & Cloud API Mapping Specification (2026-11-10):
    ``operatedMode`` is 0/1/2/4 (see :data:`OPERATED_MODE_LABELS`), the SOC
    limits are 0-100 % (start) resp. 5-100 % (exit) and the current limits are
    0-55 A, model-dependent. Those ranges are documentation for display
    entities, not validation — out-of-range readings pass through unchanged
    and missing ones stay ``None``. Writing goes through ``controls.py`` and
    validates against ``deviceSetting/params`` (customer rules of 2026-11-13).
    """

    device_sn: str | None = None
    operated_mode: int | None = None
    grid_auto_start_charge_soc: float | None = None
    grid_auto_exit_charge_soc: float | None = None
    gen_auto_start_charge_soc: float | None = None
    gen_auto_exit_charge_soc: float | None = None
    battery_max_charged_current: float | None = None
    battery_max_discharge_current: float | None = None
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False)


@dataclass(slots=True, frozen=True)
class SettingRange:
    """Allowed range of one writable setting (``deviceSetting/params``)."""

    min_value: float
    max_value: float


@dataclass(slots=True, frozen=True)
class SettingParams:
    """Ranges and enum labels the device reports for its writable settings.

    The real params body of 2026-11-13 carries 322 records for a T-REX-50K;
    ``operatedMode.rang`` is an enum spelling
    (``"0:Selling First 1:Zero Export To Grid Port …"``), the numeric fields
    carry ``"0~55"``. Both are per device, so they beat any hard-coded table.
    """

    ranges: Mapping[str, SettingRange] = field(default_factory=dict)
    mode_labels: Mapping[int, str] = field(default_factory=dict)


_PARAM_NAME_KEYS = (
    "field",
    "fieldName",
    "field_name",
    "key",
    "name",
    "param",
    "paramName",
    "code",
)
_PARAM_RANGE_KEYS = ("rang", "range", "valueRange", "value_range")
# "0~55" is the documented spelling; the comma and dash variants cover the
# samples of the customer document and the API export.
_RANGE_SPLIT = re.compile(r"[~,;]|(?<=\d)\s*-\s*(?=-?\d)")


def _parse_setting_range(value: Any) -> SettingRange | None:
    """Parse one ``rang`` value; unreadable values stay ``None``."""
    if isinstance(value, (list, tuple)) and len(value) == 2:
        low, high = _as_float(value[0]), _as_float(value[1])
    else:
        text = _clean_text(value)
        if not text:
            return None
        parts = _RANGE_SPLIT.split(text)
        if len(parts) != 2:
            return None
        low, high = _as_float(parts[0]), _as_float(parts[1])
    if low is None or high is None:
        return None
    return SettingRange(min(low, high), max(low, high))


_ENUM_RANGE_RE = re.compile(r"(-?\d+)\s*:\s*(.*?)(?=\s+-?\d+\s*:|$)")


def _parse_mode_labels(value: Any) -> dict[int, str]:
    """Parse the enum spelling of ``operatedMode.rang``.

    ``"0:Selling First 1:Zero Export To Grid Port"`` becomes
    ``{0: "Selling First", 1: "Zero Export To Grid Port"}``. Anything that is
    not a code/label list stays empty instead of being guessed.
    """
    text = _clean_text(value)
    if not text:
        return {}
    labels: dict[int, str] = {}
    for match in _ENUM_RANGE_RE.finditer(text):
        code = _as_int(match.group(1))
        label = " ".join(match.group(2).split())
        if code is not None and label:
            labels[code] = label
    return labels


def parse_setting_params(payload: Any) -> SettingParams:
    """Parse ``/openApi/cmd/deviceSetting/params``.

    Confirmed by the vendor export (2026-11-09) and a live T-REX answer
    (2026-11-13): a list of ``{fieldName, rang, unit, fieldType, …}`` records.
    A dict keyed by field name is still accepted for tolerance; anything
    unreadable is skipped instead of guessed.
    """
    records: list[tuple[str | None, Mapping[str, Any]]] = [
        (_clean_text(_first(record, _PARAM_NAME_KEYS)), record)
        for record in _records(payload)
    ]
    if not records:
        for key, value in _body(payload).items():
            if isinstance(value, Mapping):
                records.append((str(key), value))
    ranges: dict[str, SettingRange] = {}
    mode_labels: dict[int, str] = {}
    for name, record in records:
        if not name:
            continue
        raw_range = _first(record, _PARAM_RANGE_KEYS)
        if name == "operatedMode":
            labels = _parse_mode_labels(raw_range)
            if labels:
                mode_labels = labels
            continue
        parsed = _parse_setting_range(raw_range)
        if parsed is not None:
            ranges[name] = parsed
    return SettingParams(ranges=ranges, mode_labels=mode_labels)


def resolve_grid_power(power: DevicePower) -> float | None:
    """Return the grid power of one device, applying the CT replacement.

    Customer answer of 2026-11-11 (question B2): when ``gridPower`` is ``0``
    **or missing** while ``ctPower`` carries a value, the CT reading replaces
    it. Both fields use the same convention (+ import / - export) — the one
    sample with opposite signs is documented as an installation-level anomaly
    in ``docs/OPEN_API_CONTRACT.md``. A real ``0`` stays ``0``; a missing pair
    stays ``None``, never an invented zero.
    """
    grid = power.grid_power_w
    if (grid is None or grid == 0) and power.ct_power_w is not None:
        return power.ct_power_w
    return grid


def parse_plants(payload: Any) -> list[Plant]:
    """Parse ``/openApi/plants/list`` into :class:`Plant` objects."""
    plants: list[Plant] = []
    for record in _records(payload):
        plant_id = _clean_text(_first(record, _PLANT_ID_KEYS))
        if plant_id is None:
            continue
        plants.append(
            Plant(
                plant_id=plant_id,
                name=_clean_text(_first(record, _PLANT_NAME_KEYS)) or plant_id,
                status=_as_status(_first(record, _PLANT_STATUS_KEYS)),
                capacity_kwp=_as_float(_first(record, _PLANT_CAPACITY_KEYS)),
                owner=_clean_text(_first(record, _PLANT_OWNER_KEYS)),
                installed_on=_as_datetime(_first(record, _PLANT_INSTALLED_KEYS)),
                pv_power_w=_as_float(_first(record, _PLANT_POWER_KEYS)),
                raw=record,
            )
        )
    return plants


def parse_plant_power(payload: Any, plant_id: str | None = None) -> PlantPower:
    """Parse ``/openApi/data/plantPowerData/{plantId}``.

    ``emsSoc`` is the state of charge and is taken as measured: a real
    ``0 %`` is reported as ``0 %``. Other payloads spell it ``soc``/
    ``batterySoc``/``battSoc``; the aliases only fill a *missing* value, they
    never override a reported zero.
    """
    records = _records(payload)
    record = records[0] if records else _body(payload)
    soc = _as_float(_first(record, _SOC_KEYS))
    grid_power = _as_float(_first(record, ("gridPower", "gridPowerW")))
    ct_power = _as_float(_first(record, ("ctPower", "ctPowerW")))
    if grid_power in (None, 0.0) and ct_power not in (None, 0.0):
        # Customer rule of 2026-11-12: a zero/missing grid value yields to the
        # external CT. ``meterPower`` is the home load and never the grid.
        grid_power = ct_power
    return PlantPower(
        plant_id=_clean_text(_first(record, _PLANT_ID_KEYS)) or plant_id,
        pv_power_w=_as_float(_first(record, ("pvPower", "pvPowerW", "power"))),
        grid_power_w=grid_power,
        ct_power_w=ct_power,
        battery_power_w=_as_float(
            _first(record, ("batteryPower", "batteryPowerW", "battPower"))
        ),
        battery_soc=soc,
        load_power_w=_as_float(
            _first(
                record,
                ("meterPower", "loadPower", "loadPowerW", "homeLoad", "usePower"),
            )
        ),
        last_reported=_as_datetime(
            _first(record, ("dataTime", "dataTimeStr", "updateTime", "timestamp"))
        ),
        raw=record,
    )


def parse_plant_energy(payload: Any, plant_id: str | None = None) -> PlantEnergy:
    """Parse ``/openApi/data/plantDataEnergy``.

    The endpoint may return one period per call or all of them at once; both
    shapes are accepted, missing periods stay ``None``.
    """
    records = _records(payload)
    record = records[0] if records else _body(payload)
    return PlantEnergy(
        plant_id=_clean_text(_first(record, _PLANT_ID_KEYS)) or plant_id,
        solar_today_kwh=_as_float(
            _first(record, ("pvEnergyToday", "dayEnergy", "todayEnergy", "pvDay"))
        ),
        solar_month_kwh=_as_float(
            _first(record, ("pvEnergyMonth", "monthEnergy", "pvMonth"))
        ),
        solar_year_kwh=_as_float(
            _first(record, ("pvEnergyYear", "yearEnergy", "pvYear"))
        ),
        solar_total_kwh=_as_float(
            _first(record, ("pvEnergyTotal", "totalEnergy", "pvTotal"))
        ),
        grid_import_today_kwh=_as_float(
            _first(record, ("gridImportToday", "buyEnergyToday"))
        ),
        grid_export_today_kwh=_as_float(
            _first(record, ("gridExportToday", "sellEnergyToday"))
        ),
        battery_charge_today_kwh=_as_float(
            _first(record, ("batteryChargeToday", "chargeEnergyToday"))
        ),
        battery_discharge_today_kwh=_as_float(
            _first(record, ("batteryDischargeToday", "dischargeEnergyToday"))
        ),
        raw=record,
    )


def _device(record: Mapping[str, Any]) -> OpenApiDevice | None:
    device_sn = _clean_text(_first(record, _DEVICE_SN_KEYS))
    if device_sn is None:
        return None
    status = _as_device_status(_first(record, _DEVICE_STATUS_KEYS))
    online = _as_bool(_first(record, _DEVICE_ONLINE_KEYS))
    if online is None and status is not None:
        # Customer-confirmed on 2026-11-11: NM means online, OL means offline.
        # FT means the device reports a fault — that it is still communicating
        # is an assumption (a fault state usually implies a reachable device);
        # it is recorded as an open point in OPEN_API_QUESTIONS.md §11.
        # "inventory" and unknown words say nothing about the connection and
        # stay None.
        if status in (
            DEVICE_STATUS_NORMAL,
            DEVICE_STATUS_ALARM,
            DEVICE_STATUS_FAULT,
        ):
            online = True
        elif status == DEVICE_STATUS_OFFLINE:
            online = False
    return OpenApiDevice(
        device_sn=device_sn,
        plant_id=_clean_text(_first(record, _PLANT_ID_KEYS)),
        model=_clean_text(_first(record, _DEVICE_MODEL_KEYS)),
        device_type=_clean_text(_first(record, _DEVICE_TYPE_KEYS)),
        type_code=_clean_text(_first(record, _DEVICE_TYPE_CODE_KEYS)),
        sub_type_code=_clean_text(_first(record, _DEVICE_SUBTYPE_KEYS)),
        # ``firmwareVersion`` is the real field; ``moduleVersion`` is the
        # fallback the generic list offered before (customer sample 2026-11-12).
        firmware_version=_clean_text(_first(record, ("firmwareVersion", "fwVersion")))
        or _clean_text(_first(record, _DEVICE_VERSION_KEYS)),
        online=online,
        rated_power_kwp=_as_float(_first(record, _DEVICE_RATED_KEYS)),
        collector_sn=_clean_text(_first(record, _DEVICE_COLLECTOR_KEYS)),
        role=_as_device_role(_first(record, ("deviceRole", "role"))),
        alias=_clean_text(_first(record, ("alias", "deviceAlias"))),
        plant_name=_clean_text(_first(record, ("plantName", "plant_name"))),
        time_zone=_clean_text(_first(record, ("timeZone", "time_zone"))),
        hardware_version=_clean_text(
            _first(record, ("hardwareVersion", "hardware_version"))
        ),
        master_version=_clean_text(_first(record, ("masterVersion", "master_version"))),
        slave_version=_clean_text(_first(record, ("slaveVersion", "slave_version"))),
        comm_version=_clean_text(_first(record, ("commVersion", "comm_version"))),
        status=status,
        raw=record,
    )


def _history_body(payload: Any) -> Mapping[str, Any]:
    """Return the object that carries the history pagination fields."""
    if isinstance(payload, Mapping):
        data = payload.get("data")
        if isinstance(data, Mapping):
            return data
        return payload
    return {}


def history_page_count(payload: Any) -> int:
    """Return the number of pages of a history answer (1 when unknown)."""
    body = _history_body(payload)
    for key in ("totalPage", "total_pages"):
        value = _as_int(body.get(key))
        if value is not None and value > 0:
            return value
    total = _as_int(body.get("total"))
    page_size = _as_int(body.get("pageSize"))
    if total is not None and page_size:
        return max(1, (total + page_size - 1) // page_size)
    return 1


def history_records(payload: Any) -> list[Mapping[str, Any]]:
    """Return the records of one history page."""
    return _records(payload)


def parse_device_history(payload: Any, tz: tzinfo | None = None) -> DeviceTemps | None:
    """Parse ``/openApi/data/deviceDataHistory/{deviceSn}`` for temperatures.

    The endpoint returns a day of samples; the newest one wins (ordered by
    ``deviceDataTime``/``dataTimeStr``, never by list position). ``None`` means
    "no readable history" — an unexpected shape must not look like 0 °C.
    The record timestamps are plant-local; ``tz`` pins them to that zone so
    Home Assistant converts them instead of treating them as server time.
    """
    records = _records(payload)
    if not records:
        return None
    stamps = [
        (index, _as_datetime(_first(record, ("deviceDataTime", "dataTimeStr"))))
        for index, record in enumerate(records)
    ]
    known = [(stamp, index) for index, stamp in stamps if stamp is not None]
    newest = max(known)[1] if known else 0
    record = records[newest]
    return DeviceTemps(
        device_sn=_clean_text(_first(record, _DEVICE_SN_KEYS)),
        # Confirmed by the customer on 2026-11-19: tempMax is the heat sink and
        # tempMin the ambient temperature of the inverter. The devTemp* fields
        # are not part of the T-REX payload and are deliberately not read.
        heat_sink_c=_as_float(_first(record, ("tempMax", "heatSinkTemp"))),
        ambient_c=_as_float(_first(record, ("tempMin", "ambientTemp"))),
        last_reported=_localized(
            _as_datetime(_first(record, ("deviceDataTime", "dataTimeStr"))), tz
        ),
        work_mode=_work_mode_label(
            _first(record, ("workModeStr", "workModeName")),
            _first(record, ("workMode",)),
        ),
    )


def _work_mode_label(text: Any, code: Any) -> str | None:
    """Return the readable running state of one history record.

    The device sometimes sends a label (``workModeStr``); otherwise the numeric
    ``workMode`` is translated through the vendor table. An unknown code stays
    ``None`` instead of becoming a made-up label.
    """
    label = _clean_text(text)
    if label:
        return label
    try:
        value = int(float(str(code).strip()))
    except (TypeError, ValueError):
        return None
    return WORK_MODE_LABELS.get(value)


def parse_plant_day_energy(payload: Any) -> DeviceEnergy | None:
    """Parse one day of ``/openApi/data/plantDataEnergy`` into day counters.

    The real record (verified live 2026-12-14) carries the same channel names as
    the device record plus the second battery bank and the off-grid totals:

    * solar = ``generateEnergy`` (already the sum of ``pv1Energy``…``pv4Energy``)
    * grid import = ``gridInput``, grid export = ``feedOutput``
    * battery charge = ``batCharEnergy`` + ``bat2ChartEnergy``
    * battery discharge = ``batDisEnergy`` + ``batDis2Energy``
    * home consumption = ``gridTiedEnergy`` (the portal's "Home Load")

    ``None`` when the answer carries no record; a missing channel stays ``None``
    instead of becoming ``0``.
    """
    records = _records(payload)
    if not records:
        return None
    record = records[0]
    return DeviceEnergy(
        day=_clean_text(_first(record, ("dataTime", "dateStr"))),
        solar_kwh=_as_float(_first(record, ("generateEnergy",))),
        grid_import_kwh=_as_float(_first(record, ("gridInput",))),
        grid_export_kwh=_as_float(_first(record, ("feedOutput",))),
        battery_charge_kwh=_battery_sum(record, "batCharEnergy", "bat2ChartEnergy"),
        battery_discharge_kwh=_battery_sum(record, "batDisEnergy", "batDis2Energy"),
        home_kwh=_as_float(_first(record, ("gridTiedEnergy",))),
    )


def _battery_sum(record: Mapping[str, Any], first: str, second: str) -> float | None:
    """Sum two battery banks; ``None`` only when neither carries a value."""
    values = [_as_float(record.get(first)), _as_float(record.get(second))]
    known = [value for value in values if value is not None]
    return round(sum(known), 3) if known else None


def parse_device_energy(payload: Any) -> DeviceEnergy | None:
    """Parse ``/openApi/data/deviceDataEnergy`` (one day, one device)."""
    records = _records(payload)
    if not records:
        return None
    record = records[0]
    return DeviceEnergy(
        day=_clean_text(_first(record, ("dataTime", "dateStr"))),
        solar_kwh=_as_float(_first(record, ("generateEnergy",))),
        grid_import_kwh=_as_float(_first(record, ("gridInput",))),
        grid_export_kwh=_as_float(_first(record, ("feedOutput",))),
        battery_charge_kwh=_as_float(_first(record, ("batCharEnergy",))),
        battery_discharge_kwh=_as_float(_first(record, ("batDisEnergy",))),
        home_kwh=_as_float(_first(record, ("gridTiedEnergy",))),
    )


def parse_device_warns(payload: Any) -> list[DeviceWarn] | None:
    """Parse ``/openApi/data/deviceDataWarn/{deviceSn}``.

    ``data`` is a plain array (the documented sample of 2026-11-12). ``None``
    means "the answer carried no event list" — an unexpected shape must not be
    mistaken for "no faults"; an empty list is a real empty answer. Missing
    fields stay ``None`` instead of being invented.
    """
    data = payload.get("data") if isinstance(payload, Mapping) else payload
    if not isinstance(data, list):
        return None
    warns: list[DeviceWarn] = []
    for record in (item for item in data if isinstance(item, Mapping)):
        warns.append(
            DeviceWarn(
                device_sn=_clean_text(_first(record, _DEVICE_SN_KEYS)),
                name=_clean_text(
                    _first(record, ("warringName", "warningName", "name"))
                ),
                kind=_clean_text(
                    _first(record, ("warringType", "warningType", "type"))
                ),
                code=_clean_text(_first(record, ("warnCode", "warningCode", "code"))),
                reported_at=_as_datetime(
                    _first(record, ("dataTimeStr", "dataTime", "deviceDataTime"))
                ),
                time_zone=_clean_text(_first(record, ("timeZone", "time_zone"))),
            )
        )
    return warns


def parse_devices(payload: Any) -> list[OpenApiDevice]:
    """Parse ``/openApi/devices/list``."""
    devices = (_device(record) for record in _records(payload))
    return [device for device in devices if device is not None]


def parse_device_basic(payload: Any) -> OpenApiDevice | None:
    """Parse ``/openApi/data/deviceDataBasic/{deviceSn}``."""
    records = _records(payload)
    if records:
        return _device(records[0])
    body = _body(payload)
    return _device(body) if body else None


def _find_mapping_with_keys(
    value: Any, keys: Sequence[str], depth: int = 3
) -> Mapping[str, Any] | None:
    """Find the innermost/first mapping that carries any of ``keys``.

    Detail endpoints normally return the record directly under ``data``. A
    wrapper introduced by a gateway (for example ``data.powerData``) must not
    turn a valid answer into "no values"; only known field names are matched.
    """
    if depth < 0 or not isinstance(value, Mapping):
        return None
    if any(key in value for key in keys):
        return value
    for nested in value.values():
        if isinstance(nested, Mapping):
            found = _find_mapping_with_keys(nested, keys, depth - 1)
            if found is not None:
                return found
        elif isinstance(nested, list):
            for item in nested:
                if isinstance(item, Mapping):
                    found = _find_mapping_with_keys(item, keys, depth - 1)
                    if found is not None:
                        return found
    return None


_DEVICE_POWER_KEYS: Final = (
    "pvPower",
    "pvPowerW",
    "pvTotalPower",
    "emsPower",
    "batteryPower",
    "battPower",
    "gridPower",
    "gridPowerW",
    "ctPower",
    "ctPowerW",
    "meterPower",
    "loadPower",
    "loadPowerW",
    "homeLoad",
    *_SOC_KEYS,
)


def parse_device_power(payload: Any, device_sn: str | None = None) -> DevicePower:
    """Parse ``/openApi/data/devicePowerData/{deviceSn}``.

    The real body of 2026-11-11 carries numeric strings (``"pvPower": "5209"``
    in watts) plus fields this integration does not turn into entities:
    ``ctPower``, ``backupLoadPower``, ``inverterPower``, ``genPower``,
    ``smartLoadPower``, ``microInvPower`` and ``plantId`` — all of them stay
    available in :attr:`DevicePower.raw`. ``meterPower`` is the household load
    on this endpoint and on ``plantPowerData`` (customer answer 2026-11-12);
    the grid is ``gridPower`` with the ``ctPower`` replacement. Missing fields
    stay ``None``.
    """
    records = _records(payload)
    record = records[0] if records else _body(payload)
    if not any(key in record for key in _DEVICE_POWER_KEYS):
        nested = _find_mapping_with_keys(payload, _DEVICE_POWER_KEYS)
        if nested is not None:
            record = nested
    return DevicePower(
        device_sn=_clean_text(_first(record, _DEVICE_SN_KEYS)) or device_sn,
        pv_power_w=_as_float(_first(record, ("pvPower", "pvPowerW", "pvTotalPower"))),
        battery_soc=_as_float(
            # Documented field plus verified service-field aliases. The
            # aliases only fill a missing value; a measured 0 stays a real 0 %.
            _first(record, _SOC_KEYS)
        ),
        battery_power_w=_as_float(
            _first(record, ("emsPower", "batteryPower", "battPower"))
        ),
        grid_power_w=_as_float(_first(record, ("gridPower", "gridPowerW"))),
        ct_power_w=_as_float(_first(record, ("ctPower", "ctPowerW"))),
        load_power_w=_as_float(
            _first(record, ("meterPower", "loadPower", "loadPowerW", "homeLoad"))
        ),
        raw=record,
    )


def parse_device_setting(payload: Any, device_sn: str | None = None) -> DeviceSetting:
    """Parse ``/openApi/cmd/deviceSetting/{deviceSn}`` (the read direction).

    The real read body of 2026-11-11 is a **flat object** (no ``content``
    envelope) with numeric values (``"operatedMode": 1``); the ``content``
    unwrap of the write body is kept and stays inactive for this shape.
    Missing fields stay ``None``.
    """
    records = _records(payload)
    record = records[0] if records else _body(payload)
    content = record.get("content")
    if isinstance(content, Mapping):
        # The write body nests the settings under ``content``; keep any
        # sibling fields (deviceSn) by letting content win per key.
        record = {**record, **content}
    return DeviceSetting(
        device_sn=_clean_text(_first(record, _DEVICE_SN_KEYS)) or device_sn,
        operated_mode=_as_int(_first(record, _SETTING_MODE_KEYS)),
        grid_auto_start_charge_soc=_as_float(_first(record, _SETTING_GRID_START_KEYS)),
        grid_auto_exit_charge_soc=_as_float(_first(record, _SETTING_GRID_EXIT_KEYS)),
        gen_auto_start_charge_soc=_as_float(_first(record, _SETTING_GEN_START_KEYS)),
        gen_auto_exit_charge_soc=_as_float(_first(record, _SETTING_GEN_EXIT_KEYS)),
        battery_max_charged_current=_as_float(
            _first(record, _SETTING_BATT_CHARGE_KEYS)
        ),
        battery_max_discharge_current=_as_float(
            _first(record, _SETTING_BATT_DISCHARGE_KEYS)
        ),
        raw=record,
    )
