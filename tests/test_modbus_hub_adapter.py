"""Tests for the HA ModbusHub -> ModbusUnit adapter (P2)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from homeassistant.components.modbus.const import (
    CALL_TYPE_REGISTER_HOLDING,
    CALL_TYPE_REGISTER_INPUT,
)
from modbus_connection import ModbusUnit

from custom_components.felicity_energy.modbus_hub_adapter import ModbusHubUnit
from custom_components.felicity_energy.models import (
    FelicityApiError,
    FelicityConnectionError,
    FelicityNoDataError,
)


class FakeHub:
    def __init__(self, result: object | None = None) -> None:
        self._client = object()
        self.event_connected = asyncio.Event()
        self.event_connected.set()
        self.result = result
        self.calls: list[tuple] = []

    async def async_pb_call(
        self, unit: int, address: int, value: object, use_call: str
    ) -> object:
        self.calls.append((unit, address, value, use_call))
        return self.result


@pytest.mark.asyncio
async def test_adapter_implements_full_modbus_unit_protocol() -> None:
    unit = ModbusHubUnit(FakeHub(), hub_name="hub", unit_id=3)
    assert isinstance(unit, ModbusUnit)


@pytest.mark.asyncio
async def test_register_reads_use_hub_call_types() -> None:
    hub = FakeHub(SimpleNamespace(registers=[10, 20]))
    unit = ModbusHubUnit(hub, hub_name="hub", unit_id=3)

    assert await unit.read_holding_registers(100, 2) == [10, 20]
    assert hub.calls[-1] == (3, 100, 2, CALL_TYPE_REGISTER_HOLDING)

    assert await unit.read_input_registers(200, 2) == [10, 20]
    assert hub.calls[-1] == (3, 200, 2, CALL_TYPE_REGISTER_INPUT)


@pytest.mark.asyncio
async def test_none_result_is_connection_error() -> None:
    unit = ModbusHubUnit(FakeHub(None), hub_name="hub", unit_id=3)
    with pytest.raises(FelicityConnectionError, match="hub=hub, unit=3"):
        await unit.read_holding_registers(100, 1)


@pytest.mark.asyncio
async def test_response_without_registers_is_no_data_error() -> None:
    unit = ModbusHubUnit(
        FakeHub(SimpleNamespace(bits=[True])), hub_name="hub", unit_id=3
    )
    with pytest.raises(FelicityNoDataError, match="returned no data"):
        await unit.read_holding_registers(100, 1)


@pytest.mark.asyncio
async def test_short_register_response_is_no_data_error() -> None:
    unit = ModbusHubUnit(
        FakeHub(SimpleNamespace(registers=[10])), hub_name="hub", unit_id=3
    )
    with pytest.raises(FelicityNoDataError, match="returned 1 of 2 values"):
        await unit.read_holding_registers(100, 2)


@pytest.mark.asyncio
async def test_unsupported_function_codes_are_explicit() -> None:
    unit = ModbusHubUnit(FakeHub(), hub_name="hub", unit_id=3)
    with pytest.raises(FelicityApiError, match="unsupported in HA Modbus hub baseline"):
        await unit.read_exception_status()
    with pytest.raises(FelicityApiError, match="0x16 mask_write_register"):
        await unit.mask_write_register(100, 0, 1)


def test_connected_is_only_a_best_effort_hint() -> None:
    hub = FakeHub()
    unit = ModbusHubUnit(hub, hub_name="hub", unit_id=3)
    assert unit.connected is True
    hub.event_connected.clear()
    assert unit.connected is False
    hub.event_connected.set()
    hub._client = None
    assert unit.connected is False


@pytest.mark.asyncio
async def test_lifecycle_hooks_never_close_the_ha_hub() -> None:
    hub = FakeHub()
    unit = ModbusHubUnit(hub, hub_name="hub", unit_id=3)

    unit.set_message_spacing(0.1)
    unit.require_timeout(2.0)
    unit.require_connect_delay(1.0)
    unsubscribe = unit.on_connection_lost(MagicMock())
    unsubscribe()
    await unit.disconnect()

    assert hub.calls == []
