"""Offline tests for the local Modbus TCP pool and the profile match."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from types import MappingProxyType
from typing import Any

import pytest

from custom_components.felicity_energy import modbus_profiles
from custom_components.felicity_energy.modbus_profiles import (
    IVGM8K_DEVICE_TYPE,
    IVGM8K_PROFILE_ID,
    ModbusProfile,
    ProfileTrialRead,
    match_profile_id,
    match_profile_id_by_device_class,
)
from custom_components.felicity_energy.modbus_tcp_link import TcpLinkError, TcpUnitPool


class FakeUnit:
    """Stand-in for ``PymodbusUnit`` with a back-reference for identity checks."""

    def __init__(self, connection: FakeConnection, unit_id: int) -> None:
        self.connection = connection
        self.unit_id = unit_id


class FakeConnection:
    """Minimal ``ModbusConnection`` double used by the pool tests."""

    def __init__(self, host: str, port: int) -> None:
        self.host = host
        self.port = port
        self.connected = True
        self.connect_calls = 0
        self.close_calls = 0
        self.units: dict[int, FakeUnit] = {}

    async def connect(self) -> None:
        self.connect_calls += 1
        self.connected = True

    def for_unit(self, unit_id: int) -> FakeUnit:
        unit = self.units.get(unit_id)
        if unit is None:
            unit = self.units[unit_id] = FakeUnit(self, unit_id)
        return unit

    async def close(self) -> None:
        self.close_calls += 1
        self.connected = False


def _connector(created: list[FakeConnection]) -> Any:
    async def connect(host: str, port: int) -> FakeConnection:
        connection = FakeConnection(host, port)
        created.append(connection)
        return connection

    return connect


@pytest.mark.asyncio
async def test_pool_shares_one_connection_per_endpoint() -> None:
    created: list[FakeConnection] = []
    pool = TcpUnitPool(_connector(created))

    first = await pool.async_get_unit("192.168.1.10", 502, 1)
    second = await pool.async_get_unit("192.168.1.10", 502, 2)
    other = await pool.async_get_unit("192.168.1.11", 502, 1)

    assert len(created) == 2
    assert first.connection is second.connection
    assert other.connection is not first.connection


@pytest.mark.asyncio
async def test_concurrent_first_get_creates_only_one_connection() -> None:
    created: list[FakeConnection] = []

    async def slow_connect(host: str, port: int) -> FakeConnection:
        await asyncio.sleep(0)
        connection = FakeConnection(host, port)
        created.append(connection)
        return connection

    pool = TcpUnitPool(slow_connect)
    units = await asyncio.gather(
        *(pool.async_get_unit("192.168.1.10", 502, unit_id) for unit_id in (1, 2, 3, 4))
    )

    assert len(created) == 1
    assert {unit.connection for unit in units} == {created[0]}
    assert len({unit.unit_id for unit in units}) == 4


@pytest.mark.asyncio
async def test_pool_reuses_units_and_reconnects_after_a_drop() -> None:
    created: list[FakeConnection] = []
    pool = TcpUnitPool(_connector(created))

    first = await pool.async_get_unit("192.168.1.10", 502, 1)
    same = await pool.async_get_unit("192.168.1.10", 502, 1)
    assert same is first

    created[0].connected = False
    after_drop = await pool.async_get_unit("192.168.1.10", 502, 1)
    assert created[0].connect_calls == 1
    assert after_drop is first


@pytest.mark.asyncio
async def test_close_drops_every_connection_and_is_idempotent() -> None:
    created: list[FakeConnection] = []
    pool = TcpUnitPool(_connector(created))
    await pool.async_get_unit("192.168.1.10", 502, 1)
    await pool.async_get_unit("192.168.1.11", 502, 1)

    await pool.async_close()
    await pool.async_close()

    assert [connection.close_calls for connection in created] == [1, 1]
    assert pool.endpoints == ()


@pytest.mark.asyncio
async def test_invalid_endpoint_is_rejected_before_connecting() -> None:
    created: list[FakeConnection] = []
    pool = TcpUnitPool(_connector(created))

    with pytest.raises(TcpLinkError, match="invalid Modbus endpoint"):
        await pool.async_get_unit("", 502, 1)
    with pytest.raises(TcpLinkError, match="invalid Modbus endpoint"):
        await pool.async_get_unit("192.168.1.10", 0, 1)
    with pytest.raises(TcpLinkError, match="invalid Modbus unit id"):
        await pool.async_get_unit("192.168.1.10", 502, 248)
    assert created == []


@pytest.mark.asyncio
async def test_connector_failure_becomes_a_link_error() -> None:
    async def boom(host: str, port: int) -> None:
        raise OSError("connection refused")

    pool = TcpUnitPool(boom)
    with pytest.raises(TcpLinkError, match="not reachable"):
        await pool.async_get_unit("10.0.0.5", 502, 1)


def _profile(profile_id: str, prefixes: tuple[str, ...]) -> ModbusProfile:
    return ModbusProfile(
        profile_id=profile_id,
        verified=True,
        source="test fixture",
        model_prefixes=prefixes,
    )


def _registry(*profiles: ModbusProfile) -> MappingProxyType:
    return MappingProxyType({profile.profile_id: profile for profile in profiles})


def test_match_profile_uses_the_declared_model_prefix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        modbus_profiles,
        "VERIFIED_PROFILES",
        _registry(_profile("trex", ("T-REX",))),
    )
    assert match_profile_id([("trex", "T-REX-50KHP3")]) == ("trex", "unique")
    # An unrelated model must not be attributed to that profile.
    assert match_profile_id([("trex", "IVGM125")]) == (None, "mismatch")


def test_match_profile_keeps_unknown_models_when_only_one_answered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        modbus_profiles,
        "VERIFIED_PROFILES",
        _registry(_profile("trex", ("T-REX",))),
    )
    assert match_profile_id([("trex", None)]) == ("trex", "unique")
    assert match_profile_id([]) == (None, "none")


def test_match_profile_refuses_ambiguous_reads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        modbus_profiles,
        "VERIFIED_PROFILES",
        _registry(
            _profile("trex", ("T-REX",)),
            _profile("generic", ()),
        ),
    )
    assert match_profile_id([("trex", "T-REX"), ("generic", None)]) == (
        None,
        "ambiguous",
    )


def test_device_class_match_uses_major_and_subtype() -> None:
    read = ProfileTrialRead(
        profile_id=IVGM8K_PROFILE_ID,
        device_type=IVGM8K_DEVICE_TYPE,
        device_sub_type=1,
    )
    assert match_profile_id_by_device_class([read]) == (IVGM8K_PROFILE_ID, "unique")
    assert match_profile_id_by_device_class([replace(read, device_type=0x152)]) == (
        None,
        "unsupported_class",
    )
    assert match_profile_id_by_device_class([replace(read, device_type=None)]) == (
        None,
        "mismatch",
    )
    assert match_profile_id_by_device_class([]) == (None, "none")
