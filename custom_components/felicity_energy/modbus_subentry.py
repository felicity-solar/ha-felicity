"""Pure rules for Modbus device subentries.

Deliberately free of Home Assistant imports: the config flow and the tests
share these checks, and the duplicate-endpoint rule must be testable without a
running Home Assistant.  The helpers accept anything dict-like, so both a
``ConfigSubentry`` (attribute access) and a pending ``ConfigSubentryData``
dict (key access) work.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from .const import (
    CONF_MODBUS_HOST,
    CONF_MODBUS_PORT,
    CONF_MODBUS_UNIT_ID,
    DEFAULT_MODBUS_PORT,
    SUBENTRY_MODBUS_DEVICE,
)

PLANT_NAME = "plant_name"


def subentry_field(sub: Any, key: str, default: Any = None) -> Any:
    """Read a field from either a ConfigSubentry or a ConfigSubentryData dict."""
    if isinstance(sub, dict):
        return sub.get(key, default)
    return getattr(sub, key, default)


def device_subentries(entry: Any) -> list[Any]:
    """Return the Modbus device subentries of an entry (or a pending view)."""
    subs = getattr(entry, "subentries", {})
    values = subs.values() if hasattr(subs, "values") else subs
    return [
        sub
        for sub in values
        if subentry_field(sub, "subentry_type") == SUBENTRY_MODBUS_DEVICE
    ]


def endpoint_taken(
    entry: Any,
    host: str,
    port: int,
    unit_id: int = 1,
    exclude: str = "",
) -> bool:
    """Check ``host:port#unit`` duplicates, ignoring the edited subentry.

    ``exclude`` is the subentry id being reconfigured: a device must be allowed
    to keep its own endpoint while the duplicate check still blocks a unit that
    another inverter uses.
    """
    wanted_host = str(host or "").strip()
    for sub in device_subentries(entry):
        if exclude and str(subentry_field(sub, "subentry_id", "")) == exclude:
            continue
        data = subentry_field(sub, "data", {}) or {}
        if str(data.get(CONF_MODBUS_HOST) or "").strip() != wanted_host:
            continue
        if str(data.get(CONF_MODBUS_PORT) or "") != str(port):
            continue
        if str(data.get(CONF_MODBUS_UNIT_ID) or 1) == str(unit_id or 1):
            return True
    return False


def endpoint_label(device: Mapping[str, Any]) -> str:
    """Render ``host:port`` (plus ``#unit`` when it is not unit 1)."""
    host = str(device.get(CONF_MODBUS_HOST) or "").strip()
    port = device.get(CONF_MODBUS_PORT) or DEFAULT_MODBUS_PORT
    unit = int(device.get(CONF_MODBUS_UNIT_ID) or 1)
    label = f"{host}:{port}"
    return label if unit == 1 else f"{label}#{unit}"


def plant_groups(
    devices: list[dict[str, Any]],
) -> list[tuple[str, str, list[dict[str, Any]]]]:
    """Group devices by trimmed plant name, keeping the first-seen order.

    Devices that share a name form one energy system (customer mock-up
    2026-12-14); the spelling of the first device is kept for the title.
    """
    groups: dict[str, list[dict[str, Any]]] = {}
    display: dict[str, str] = {}
    for device in devices:
        raw = str(device.get(PLANT_NAME) or "").strip()
        key = raw.casefold()
        display.setdefault(key, raw)
        groups.setdefault(key, []).append(device)
    return [(key, display[key], members) for key, members in groups.items()]


def plant_id(name: str, taken: set[str]) -> str:
    """Derive a stable plant id from its name, avoiding collisions."""
    slug = re.sub(r"[^0-9a-z]+", "-", name.strip().casefold()).strip("-")
    base = f"tcp-{slug or 'plant'}"
    candidate = base
    index = 2
    while candidate in taken:
        candidate = f"{base}-{index}"
        index += 1
    return candidate
