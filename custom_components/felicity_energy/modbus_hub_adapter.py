"""Adapter turning a Home Assistant ``ModbusHub`` into a ``ModbusUnit``.

The device model only ever sees the backend-neutral ``modbus_connection.ModbusUnit``
protocol.  This module bridges that protocol to the YAML hub owned by Home
Assistant; it never opens, closes or reconnects a socket itself — the hub does.

HA's ``async_pb_call`` cannot surface the underlying pymodbus exception: it logs
and returns ``None`` for a missing client, a pymodbus error, a ``None`` response
and an ``isError()`` response alike.  The adapter therefore does a best-effort
classification and always logs hub name, unit id and address.  It must not
pretend it received a structured Modbus exception.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, NoReturn

from homeassistant.components.modbus.const import (
    CALL_TYPE_COIL,
    CALL_TYPE_DISCRETE,
    CALL_TYPE_REGISTER_HOLDING,
    CALL_TYPE_REGISTER_INPUT,
    CALL_TYPE_WRITE_COIL,
    CALL_TYPE_WRITE_COILS,
    CALL_TYPE_WRITE_REGISTER,
    CALL_TYPE_WRITE_REGISTERS,
)

from .models import FelicityApiError, FelicityConnectionError, FelicityNoDataError

if TYPE_CHECKING:
    from homeassistant.components.modbus.modbus import ModbusHub

_LOGGER = logging.getLogger(__name__)


class ModbusHubUnit:
    """A single unit on a shared YAML Modbus hub.

    Implements the complete ``modbus_connection.ModbusUnit`` protocol so no
    ``cast`` is needed when injecting it into ``Component``.  Function codes the
    HA hub baseline cannot bridge raise :class:`FelicityApiError` explicitly.
    """

    def __init__(self, hub: ModbusHub, *, hub_name: str, unit_id: int) -> None:
        self._hub = hub
        self.hub_name = hub_name
        self.unit_id = unit_id

    # -- identity ------------------------------------------------------------
    @property
    def connected(self) -> bool:
        """Best-effort hint only: never use as a read/write precondition.

        HA sets ``event_connected`` both on a successful connect and in
        ``async_close`` and never clears it, so a closed hub still reports True.
        Checking the private client makes the hint closer to reality.  Neither
        value guarantees the next request succeeds — only ``async_pb_call``
        does.
        """
        client = getattr(self._hub, "_client", None)
        return client is not None and bool(
            getattr(self._hub, "event_connected", None)
            and self._hub.event_connected.is_set()
        )

    # -- internal helpers ----------------------------------------------------
    def _unsupported(self, fc: str) -> NoReturn:
        raise FelicityApiError(
            f"Modbus function {fc} unsupported in HA Modbus hub baseline "
            f"(hub={self.hub_name}, unit={self.unit_id})"
        )

    async def _read(
        self, address: int, count: int, use_call: str, attr: str, label: str
    ) -> list:
        result = await self._hub.async_pb_call(self.unit_id, address, count, use_call)
        if result is None:
            _LOGGER.warning(
                "Modbus %s failed (hub=%s, unit=%s, address=%s, count=%s, result=None)",
                label,
                self.hub_name,
                self.unit_id,
                address,
                count,
            )
            raise FelicityConnectionError(
                f"Modbus {label} failed (hub={self.hub_name}, unit={self.unit_id}, "
                f"address={address})"
            )
        values = getattr(result, attr, None)
        if values is None:
            _LOGGER.warning(
                "Modbus %s returned no %s (hub=%s, unit=%s, address=%s, result=%s)",
                label,
                attr,
                self.hub_name,
                self.unit_id,
                address,
                result,
            )
            raise FelicityNoDataError(
                f"Modbus {label} returned no data (hub={self.hub_name}, "
                f"unit={self.unit_id}, address={address})"
            )
        result_values = list(values)
        if len(result_values) < count:
            _LOGGER.warning(
                "Modbus %s returned %d of %d values (hub=%s, unit=%s, address=%s)",
                label,
                len(result_values),
                count,
                self.hub_name,
                self.unit_id,
                address,
            )
            raise FelicityNoDataError(
                f"Modbus {label} returned {len(result_values)} of {count} values "
                f"(hub={self.hub_name}, unit={self.unit_id}, address={address})"
            )
        return result_values

    async def _write(
        self, address: int, value: object, use_call: str, label: str
    ) -> None:
        result = await self._hub.async_pb_call(self.unit_id, address, value, use_call)  # type: ignore[arg-type]
        if result is None:
            _LOGGER.warning(
                "Modbus %s failed (hub=%s, unit=%s, address=%s, result=None)",
                label,
                self.hub_name,
                self.unit_id,
                address,
            )
            raise FelicityConnectionError(
                f"Modbus {label} failed (hub={self.hub_name}, unit={self.unit_id}, "
                f"address={address})"
            )

    # -- raw register I/O ----------------------------------------------------
    async def read_holding_registers(self, address: int, count: int) -> list[int]:
        return await self._read(
            address, count, CALL_TYPE_REGISTER_HOLDING, "registers", "holding read"
        )

    async def read_input_registers(self, address: int, count: int) -> list[int]:
        return await self._read(
            address, count, CALL_TYPE_REGISTER_INPUT, "registers", "input read"
        )

    async def write_register(self, address: int, value: int) -> None:
        await self._write(address, value, CALL_TYPE_WRITE_REGISTER, "register write")

    async def write_registers(self, address: int, values: list[int]) -> None:
        await self._write(address, values, CALL_TYPE_WRITE_REGISTERS, "registers write")

    # -- coil / discrete-input I/O -------------------------------------------
    async def read_coils(self, address: int, count: int) -> list[bool]:
        return await self._read(address, count, CALL_TYPE_COIL, "bits", "coil read")

    async def read_discrete_inputs(self, address: int, count: int) -> list[bool]:
        return await self._read(
            address, count, CALL_TYPE_DISCRETE, "bits", "discrete read"
        )

    async def write_coil(self, address: int, value: bool) -> None:
        await self._write(address, value, CALL_TYPE_WRITE_COIL, "coil write")

    async def write_coils(self, address: int, values: list[bool]) -> None:
        await self._write(address, values, CALL_TYPE_WRITE_COILS, "coils write")

    # -- function codes unsupported by the HA hub baseline -------------------
    async def read_exception_status(self) -> int:  # 0x07
        self._unsupported("0x07 read_exception_status")

    async def report_server_id(self) -> bytes:  # 0x11
        self._unsupported("0x11 report_server_id")

    async def mask_write_register(
        self, address: int, and_mask: int, or_mask: int
    ) -> None:  # 0x16
        self._unsupported("0x16 mask_write_register")

    async def read_write_registers(
        self,
        read_address: int,
        read_count: int,
        write_address: int,
        write_values: list[int],
    ) -> list[int]:  # 0x17
        self._unsupported("0x17 read_write_registers")

    async def read_fifo_queue(self, address: int) -> list[int]:  # 0x18
        self._unsupported("0x18 read_fifo_queue")

    async def read_device_identification(self) -> dict[int, bytes]:  # 0x2B/0x0E
        self._unsupported("0x2B read_device_identification")

    async def read_file_record(
        self, file: int, record: int, length: int
    ) -> list[int]:  # 0x14
        self._unsupported("0x14 read_file_record")

    async def write_file_record(
        self, file: int, record: int, values: list[int]
    ) -> None:  # 0x15
        self._unsupported("0x15 write_file_record")

    async def diagnostics(self, sub_function: int, data: int = 0) -> int:  # 0x08
        self._unsupported("0x08 diagnostics")

    async def get_comm_event_counter(self) -> tuple[bool, int]:  # 0x0B
        self._unsupported("0x0B get_comm_event_counter")

    async def get_comm_event_log(self) -> bytes:  # 0x0C
        self._unsupported("0x0C get_comm_event_log")

    # -- pacing / lifecycle hooks (no-ops: the YAML hub owns pacing) ----------
    def set_message_spacing(self, seconds: float) -> None:
        _LOGGER.debug(
            "set_message_spacing ignored (hub=%s, unit=%s)", self.hub_name, self.unit_id
        )

    def require_timeout(self, seconds: float | None) -> None:
        _LOGGER.debug(
            "require_timeout ignored (hub=%s, unit=%s)", self.hub_name, self.unit_id
        )

    def require_connect_delay(self, seconds: float | None) -> None:
        _LOGGER.debug(
            "require_connect_delay ignored (hub=%s, unit=%s)",
            self.hub_name,
            self.unit_id,
        )

    def on_connection_lost(self, callback: Callable[[], None]) -> Callable[[], None]:
        """Return a no-op unsubscribe (the HA hub has no public loss event)."""
        return lambda: None

    async def disconnect(self) -> None:
        """Never close a hub owned by Home Assistant."""
