"""Offline tests for the Modbus write router (raw encodes, role guard)."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from modbus_connection.exceptions import ModbusConnectionError
from modbus_connection.mock import MockModbusConnection

from custom_components.felicity_energy.const import (
    CONF_MODBUS_DEFAULT_PROFILE,
    CONF_MODBUS_HUB_NAME,
)
from custom_components.felicity_energy.device_ref import DeviceRef
from custom_components.felicity_energy.modbus_profiles import (
    SIMULATED_TREX_PROFILE,
    ModbusProfile,
    RegisterSpec,
    WriteSpec,
)
from custom_components.felicity_energy.modbus_provider import FelicityModbusProvider
from custom_components.felicity_energy.modbus_write_router import ModbusWriteRouter
from custom_components.felicity_energy.models import (
    FelicityApiError,
    FelicityConnectionError,
)

SOC_FIELD = "grid_auto_start_charge_soc"


def writable_profile(*, role_code: int = 2) -> ModbusProfile:
    """Simulated layout made writable, with 0.1 scaling on the SOC limit."""
    fields = dict(SIMULATED_TREX_PROFILE.fields)
    fields[SOC_FIELD] = RegisterSpec(201, "u16", scale=0.1, nan=0xFFFF)
    writes = dict(SIMULATED_TREX_PROFILE.writes)
    writes[SOC_FIELD] = WriteSpec(201, minimum=0, maximum=100, scale=0.1)
    return replace(
        SIMULATED_TREX_PROFILE,
        profile_id="test_router_writable",
        verified=True,
        supports_writes=True,
        revision=30,
        fields=fields,
        writes=writes,
    )


def make_unit(*, role: int = 2) -> object:
    unit = MockModbusConnection().for_unit(1)
    unit.holding.update(
        {
            100: [1],
            101: [0xFFFF],
            102: [55],
            103: [2],
            104: [2],
            105: [0],
            106: [3],
            200: [1],
            201: [300],
            202: [80],
            204: [role],
            205: [0] * 16,
            221: [0] * 8,
            229: [0] * 8,
        }
    )
    return unit


def make_ref() -> DeviceRef:
    return DeviceRef(
        plant_id="p1",
        device_key="device-1",
        hub_name="hub",
        unit_id=1,
        profile="test_router_writable",
        device_sn=None,
    )


def make_provider(profile: ModbusProfile) -> FelicityModbusProvider:
    provider = FelicityModbusProvider(
        MagicMock(),
        SimpleNamespace(
            data={
                CONF_MODBUS_HUB_NAME: "hub",
                CONF_MODBUS_DEFAULT_PROFILE: profile.profile_id,
            },
            options={},
        ),
        allow_simulated_profiles=True,
    )
    provider._profile_for = lambda ref: profile  # type: ignore[method-assign]
    return provider


@pytest.mark.asyncio
async def test_raw_write_scales_once(monkeypatch: pytest.MonkeyPatch) -> None:
    unit = make_unit()
    profile = writable_profile()
    monkeypatch.setattr(
        "custom_components.felicity_energy.modbus_provider.acquire_unit",
        lambda hass, ref: unit,
    )
    router = ModbusWriteRouter(make_provider(profile))
    ref = make_ref()

    assert router.supports_writes(ref) is True
    raw = await router.async_encode(ref, SOC_FIELD, 30.0)
    assert raw == 300
    assert await router.async_read_current(ref, SOC_FIELD) == 300
    await router.async_write_raw(ref, SOC_FIELD, 300)
    assert unit.holding[201] == 300

    raw = await router.async_encode(ref, SOC_FIELD, 55.5)
    await router.async_write_raw(ref, SOC_FIELD, raw)
    assert unit.holding[201] == 555


@pytest.mark.asyncio
async def test_role_guard_blocks_raw_write(monkeypatch: pytest.MonkeyPatch) -> None:
    unit = make_unit(role=1)
    profile = writable_profile()
    monkeypatch.setattr(
        "custom_components.felicity_energy.modbus_provider.acquire_unit",
        lambda hass, ref: unit,
    )
    router = ModbusWriteRouter(make_provider(profile))

    with pytest.raises(FelicityApiError, match="not verified"):
        await router.async_write_raw(make_ref(), SOC_FIELD, 300)
    assert unit.holding[201] == [300]


@pytest.mark.asyncio
async def test_third_party_modbus_error_is_translated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    unit = make_unit()
    profile = writable_profile()
    monkeypatch.setattr(
        "custom_components.felicity_energy.modbus_provider.acquire_unit",
        lambda hass, ref: unit,
    )

    async def boom(*args: object, **kwargs: object) -> None:
        raise ModbusConnectionError("link dropped")

    monkeypatch.setattr(unit, "read_holding_registers", boom)
    router = ModbusWriteRouter(make_provider(profile))
    with pytest.raises(FelicityConnectionError, match="Modbus connection failed"):
        await router.async_read_current(make_ref(), SOC_FIELD)


def test_settings_for_exposes_profile_ranges() -> None:
    profile = writable_profile()
    router = ModbusWriteRouter(make_provider(profile))
    params = router.settings_for(make_ref())

    assert params.ranges[SOC_FIELD].min_value == 0
    assert params.ranges[SOC_FIELD].max_value == 100
    # Number entities look ranges up by the service API field name.
    assert params.ranges["gridAutoStartChargeSoc"].max_value == 100
    assert params.mode_labels == {
        0: "Self-use",
        1: "Charge",
        2: "Discharge",
    }


def test_read_only_profile_reports_no_writes() -> None:
    router = ModbusWriteRouter(make_provider(SIMULATED_TREX_PROFILE))
    assert router.supports_writes(make_ref()) is False
