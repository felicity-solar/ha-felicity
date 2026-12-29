"""Resolve a backend-neutral ``ModbusUnit`` for one device.

The current baseline resolves the YAML hub on every acquire: HA replaces hub
objects on ``modbus.reload`` and closes the old ones, so caching a hub here
would keep a stale connection alive.  ``clear_cache()`` exists only so the
reload listener has a single call to make.

The future ``async_get_unit`` path is deliberately feature-detected but not
enabled.  The switch to ``AsyncGetUnitAdapter`` must happen before HA 2027.10;
the integration version for that switch is still open.  Until then a runtime
that happens to expose the new API must not change the connection path.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .device_ref import DeviceRef
from .modbus_hub_adapter import ModbusHubUnit
from .models import FelicityApiError, FelicityConnectionError

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from modbus_connection import ModbusUnit

ASYNC_GET_UNIT_ENABLED: bool = False


class ModbusHubMissingError(FelicityConnectionError):
    """The named YAML Modbus hub does not exist."""


class ModbusUnitConfigurationError(FelicityApiError):
    """A DeviceRef lacks the hub name or unit id required by the current link."""


def clear_cache() -> None:
    """No-op: hubs are resolved fresh on every acquire to survive reload."""
    return None


def supports_async_get_unit() -> bool:
    """Return True when the running HA exposes the future shared-unit API.

    This is diagnostics for the planned switch only.  It is never consulted by
    :func:`acquire_unit` while :data:`ASYNC_GET_UNIT_ENABLED` is False.
    """
    try:
        import homeassistant.components.modbus as modbus
    except ImportError:
        return False
    return hasattr(modbus, "async_get_unit") and hasattr(
        modbus, "async_get_temporary_unit"
    )


def acquire_unit(hass: HomeAssistant, ref: DeviceRef) -> ModbusUnit:
    """Return a live ``ModbusUnit`` for ``ref`` without caching the hub.

    ``get_hub`` raises ``KeyError`` for an unknown hub; that is mapped to a
    connection error so setup and poll paths can classify it consistently.
    """
    if not ref.hub_name or ref.unit_id is None:
        raise ModbusUnitConfigurationError(
            "Modbus device needs both hub_name and unit_id"
        )

    try:
        import homeassistant.components.modbus as modbus
    except ImportError as err:  # pragma: no cover - HA is a runtime dependency
        raise ModbusHubMissingError(
            "Home Assistant modbus integration is unavailable"
        ) from err

    if ASYNC_GET_UNIT_ENABLED and supports_async_get_unit():
        # Reserved for AsyncGetUnitAdapter.  Enabling this before the adapter
        # exists would silently change the connection owner, so the switch is
        # an explicit, versioned decision rather than accidental feature use.
        raise ModbusUnitConfigurationError(
            "AsyncGetUnitAdapter is not enabled in this integration version"
        )

    get_hub = getattr(modbus, "get_hub", None)
    if get_hub is None:
        raise ModbusHubMissingError(
            f"Home Assistant modbus integration has no get_hub for {ref.hub_name!r}"
        )
    try:
        hub: Any = get_hub(hass, ref.hub_name)
    except KeyError as err:
        raise ModbusHubMissingError(
            f"Modbus hub {ref.hub_name!r} is not configured"
        ) from err
    return ModbusHubUnit(hub, hub_name=ref.hub_name, unit_id=ref.unit_id)
