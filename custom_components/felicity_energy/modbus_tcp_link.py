"""Own Modbus TCP connections for locally addressed inverters.

The local data source connects straight to ``host:port`` (customer request
2026-12-14, UI mock-up): no YAML ``modbus`` hub is required, so the integration
owns the sockets and must close them on unload.

One connection is shared per ``host:port``; every inverter on that endpoint
gets its own unit handle from :meth:`ModbusConnection.for_unit`.  ``pymodbus``
is imported lazily so the pure unit tests do not need the runtime backend.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any, Final

from .models import FelicityConnectionError

if TYPE_CHECKING:
    from modbus_connection import ModbusUnit

_LOGGER = logging.getLogger(__name__)

MODBUS_CONNECT_TIMEOUT: Final = 5.0

ConnectCallback = Callable[[str, int], Awaitable[Any]]


class TcpLinkError(FelicityConnectionError):
    """A local Modbus endpoint could not be opened."""


async def _connect_pymodbus(host: str, port: int) -> Any:
    """Open one real TCP connection through the pymodbus backend.

    Imported lazily: ``modbus_connection.pymodbus`` pulls ``pymodbus``, which is
    provided by Home Assistant's Modbus integration and absent from the pure
    test environment.
    """
    from modbus_connection.pymodbus import connect_tcp

    return await connect_tcp(host, port=port, timeout=MODBUS_CONNECT_TIMEOUT)


class TcpUnitPool:
    """Share one connection per endpoint and hand out unit handles."""

    def __init__(self, connect: ConnectCallback | None = None) -> None:
        self._connect = connect or _connect_pymodbus
        self._links: dict[tuple[str, int], Any] = {}
        self._units: dict[tuple[str, int, int], Any] = {}
        # Serialise connect / close so concurrent first access to one endpoint
        # cannot open extra sockets that nobody owns or closes.
        self._connect_lock = asyncio.Lock()

    @property
    def endpoints(self) -> tuple[tuple[str, int], ...]:
        """Return the endpoints with a live connection (diagnostics/tests)."""
        return tuple(self._links)

    async def async_get_unit(self, host: str, port: int, unit_id: int) -> ModbusUnit:
        """Return a unit handle, opening or re-connecting the endpoint first."""
        if not host or not 1 <= port <= 65535:
            raise TcpLinkError(f"invalid Modbus endpoint {host!r}:{port}")
        if not 1 <= unit_id <= 247:
            raise TcpLinkError(f"invalid Modbus unit id {unit_id}")

        key = (host, port)
        unit_key = (host, port, unit_id)
        async with self._connect_lock:
            connection = self._links.get(key)
            if connection is None:
                connection = await self._async_connect(host, port)
                self._links[key] = connection
                # A fresh connection invalidates every handle bound to it.
                for stale in [item for item in self._units if item[:2] == key]:
                    del self._units[stale]
            else:
                reconnect = getattr(connection, "connect", None)
                if not getattr(connection, "connected", True) and reconnect is not None:
                    try:
                        await reconnect()
                    except Exception as err:
                        self._drop(key)
                        raise TcpLinkError(
                            f"Modbus endpoint {host}:{port} did not reconnect"
                        ) from err

            unit = self._units.get(unit_key)
            if unit is None:
                for_unit = getattr(connection, "for_unit", None)
                if for_unit is None:  # pragma: no cover - defensive, backend contract
                    self._drop(key)
                    raise TcpLinkError("Modbus connection has no unit factory")
                unit = for_unit(unit_id)
                self._units[unit_key] = unit
            return unit

    def unit_for(self, host: str, port: int, unit_id: int) -> Any | None:
        """Return an already created handle without opening a connection."""
        return self._units.get((host, port, unit_id))

    def _drop(self, key: tuple[str, int]) -> None:
        self._links.pop(key, None)
        for stale in [item for item in self._units if item[:2] == key]:
            del self._units[stale]

    async def _async_connect(self, host: str, port: int) -> Any:
        try:
            return await self._connect(host, port)
        except Exception as err:
            raise TcpLinkError(
                f"Modbus endpoint {host}:{port} is not reachable: {type(err).__name__}"
            ) from err

    async def async_close(self) -> None:
        """Close every connection this pool opened; safe to call twice."""
        async with self._connect_lock:
            links = list(self._links.values())
            self._links.clear()
            self._units.clear()
            for connection in links:
                close = getattr(connection, "close", None)
                if close is None:
                    continue
                try:
                    await close()
                except Exception as err:  # a failed close must not break unload
                    _LOGGER.debug(
                        "Closing a Modbus TCP connection failed: %s", type(err).__name__
                    )
