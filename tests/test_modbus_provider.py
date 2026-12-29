"""Offline tests for the Modbus provider and snapshot mapping (P2)."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from modbus_connection.exceptions import (
    ModbusConnectionError,
    ModbusExceptionError,
)
from modbus_connection.mock import MockModbusConnection

from custom_components.felicity_energy.const import (
    CONF_GRID_POWER_SIGN,
    CONF_MODBUS_DEFAULT_PROFILE,
    CONF_MODBUS_HUB_NAME,
    GRID_SIGN_POSITIVE_EXPORT,
)
from custom_components.felicity_energy.device_ref import DeviceRef
from custom_components.felicity_energy.modbus_profiles import (
    IVGM8K_DEVICE_TYPE,
    IVGM8K_PROFILE,
    SIMULATED_TREX_PROFILE,
    RegisterSpec,
)
from custom_components.felicity_energy.modbus_provider import FelicityModbusProvider
from custom_components.felicity_energy.models import (
    FelicityApiError,
    FelicityConnectionError,
    FelicityNoDataError,
    FelicitySnapshot,
)


def make_ref() -> DeviceRef:
    return DeviceRef(
        plant_id="p1",
        device_key="device-1",
        hub_name="hub",
        unit_id=1,
        profile=SIMULATED_TREX_PROFILE.profile_id,
        device_sn=None,
    )


def make_entry(**options: object) -> SimpleNamespace:
    return SimpleNamespace(
        data={
            CONF_MODBUS_HUB_NAME: "hub",
            CONF_MODBUS_DEFAULT_PROFILE: SIMULATED_TREX_PROFILE.profile_id,
        },
        options=options,
    )


def make_provider(**options: object) -> FelicityModbusProvider:
    return FelicityModbusProvider(
        MagicMock(), make_entry(**options), allow_simulated_profiles=True
    )


def make_unit() -> object:
    connection = MockModbusConnection()
    unit = connection.for_unit(1)
    unit.holding.update(
        {
            100: [1],
            101: [0xFFFF],
            102: [55],
            103: [2],
            104: [2],
            105: [0],
            106: [3],
            120: [1],
            204: [2],
        }
    )
    return unit


@pytest.mark.asyncio
async def test_snapshot_uses_modbus_source_and_keeps_physical_grid_channels(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    unit = make_unit()
    monkeypatch.setattr(
        "custom_components.felicity_energy.modbus_provider.acquire_unit",
        lambda hass, ref: unit,
    )
    provider = make_provider()

    snapshot = await provider.async_get_snapshot(make_ref())
    assert isinstance(snapshot, FelicitySnapshot)
    assert snapshot.source == "modbus"
    assert snapshot.solar_power_w == 1000.0
    assert snapshot.grid_power_w == 2000.0
    assert snapshot.grid_import_power_w == 2000.0
    assert snapshot.grid_export_power_w == 0.0
    assert snapshot.open_grid_power_w == 2000.0


@pytest.mark.asyncio
async def test_grid_sign_only_changes_display_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    unit = make_unit()
    monkeypatch.setattr(
        "custom_components.felicity_energy.modbus_provider.acquire_unit",
        lambda hass, ref: unit,
    )
    provider = make_provider(**{CONF_GRID_POWER_SIGN: GRID_SIGN_POSITIVE_EXPORT})

    snapshot = await provider.async_get_snapshot(make_ref())
    assert snapshot.grid_power_w == -2000.0
    assert snapshot.grid_import_power_w == 2000.0
    assert snapshot.grid_export_power_w == 0.0
    assert snapshot.open_grid_power_w == 2000.0


@pytest.mark.asyncio
async def test_no_usable_measurement_raises_no_data(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    unit = make_unit()
    unit.holding[100] = [0xFFFF]
    unit.holding[101] = [0x8000]
    unit.holding[102] = [0xFFFF]
    unit.holding[103] = [0x8000]
    unit.holding[106] = [0xFFFF]
    monkeypatch.setattr(
        "custom_components.felicity_energy.modbus_provider.acquire_unit",
        lambda hass, ref: unit,
    )

    with pytest.raises(FelicityNoDataError, match="no usable measurement"):
        await make_provider().async_get_snapshot(make_ref())


def test_capabilities_follow_profile_not_provider() -> None:
    provider = make_provider()
    caps = provider.capabilities_for(make_ref())
    assert caps.needs_time_zone_prime is False
    assert caps.native_energy is False
    assert caps.supports_writes is False
    assert caps.supports_plant_totals is True

    with pytest.raises(FelicityApiError, match="unsupported Modbus profile"):
        FelicityModbusProvider(MagicMock(), make_entry()).capabilities_for(make_ref())


@pytest.mark.asyncio
async def test_third_party_errors_are_translated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = make_provider()
    device = MagicMock()
    device.async_update = AsyncMock(side_effect=ModbusConnectionError("down"))
    monkeypatch.setattr(provider, "async_get_device", AsyncMock(return_value=device))

    with pytest.raises(FelicityConnectionError):
        await provider.async_get_snapshot(make_ref())

    device.async_update = AsyncMock(side_effect=ModbusExceptionError(2))
    with pytest.raises(FelicityApiError):
        await provider.async_get_snapshot(make_ref())


@pytest.mark.asyncio
async def test_plant_totals_are_not_read_from_modbus() -> None:
    assert await make_provider().async_get_plant_totals("p1") is None


@pytest.mark.asyncio
async def test_native_energy_is_used_only_when_profile_declares_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    unit = make_unit()
    energy_fields = {
        "solar_energy_kwh": RegisterSpec(300, "u32", scale=0.01),
        "grid_import_energy_kwh": RegisterSpec(302, "u32", scale=0.01),
        "grid_export_energy_kwh": RegisterSpec(304, "u32", scale=0.01),
        "battery_charge_energy_kwh": RegisterSpec(306, "u32", scale=0.01),
        "battery_discharge_energy_kwh": RegisterSpec(308, "u32", scale=0.01),
        "home_energy_kwh": RegisterSpec(310, "u32", scale=0.01),
    }
    profile = replace(
        SIMULATED_TREX_PROFILE,
        profile_id="native_energy_test",
        native_energy=True,
        fields={**SIMULATED_TREX_PROFILE.fields, **energy_fields},
        read_blocks=(*SIMULATED_TREX_PROFILE.read_blocks, (300, 311)),
        revision=5,
    )
    for address in (300, 302, 304, 306, 308, 310):
        unit.holding[address] = [0, 12345]

    plain = make_provider()
    assert await plain.async_get_device_energy(make_ref()) is None

    monkeypatch.setattr(
        "custom_components.felicity_energy.modbus_provider.acquire_unit",
        lambda hass, ref: unit,
    )
    provider = make_provider()
    provider.default_profile = profile.profile_id
    provider.allow_simulated_profiles = True
    provider._devices.clear()
    monkeypatch.setattr(
        "custom_components.felicity_energy.modbus_provider.get_profile",
        lambda profile_id, *, allow_simulated=False: profile,
    )

    energy = await provider.async_get_device_energy(make_ref())
    assert energy is not None
    assert energy.solar_kwh == pytest.approx(123.45)
    assert energy.home_kwh == pytest.approx(123.45)
    assert energy.day is not None


def test_profile_for_passes_stored_device_class(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, int] = {}

    def fake_get_profile(
        profile_id: str, *, allow_simulated: bool = False, **class_kwargs: int
    ) -> object:
        captured.update(class_kwargs)
        return SIMULATED_TREX_PROFILE

    monkeypatch.setattr(
        "custom_components.felicity_energy.modbus_provider.get_profile",
        fake_get_profile,
    )
    ref = replace(make_ref(), device_type=IVGM8K_DEVICE_TYPE, device_sub_type=7)

    assert make_provider()._profile_for(ref) is SIMULATED_TREX_PROFILE
    assert captured == {"device_type": IVGM8K_DEVICE_TYPE, "device_sub_type": 7}


@pytest.mark.asyncio
async def test_ivgm8k_without_day_month_registers_uses_lifetime_counters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Refused day/month blocks fall back to the readable lifetime counters."""
    from modbus_connection.exceptions import IllegalDataAddressError

    from custom_components.felicity_energy.modbus_profiles import (
        IVGM8K_OPTIONAL_ENERGY_BLOCKS,
        IVGM8K_PROFILE,
    )

    connection = MockModbusConnection()
    unit = connection.for_unit(1)
    unit.holding.update(
        {
            0xF800: [IVGM8K_DEVICE_TYPE],
            0xF801: [1],
            0x1100: [3],
            0x110B: [0, 0, 0, 0, 0, 0],
            0x1112: [0, 0, 0, 0, 0, 0],
            0x1128: [1000],
            0x1129: [500],
            0x1138: [455],
            0x1173: [1200],
            0x1174: [0],
            0x1175: [100],
            0x1120: [500],
            0x1121: [400],
            0x1122: [300],
            0x5104: [0] * 16,
            0xF804: [123, 4567, 8901, 2345, 6789, 18],
            0xF80B: [10],
            # Lifetime counters (0.1 kWh) still served by older firmware.
            0x1195: [0, 1000],
            0x1197: [0, 500],
            0x119D: [0, 200],
            0x119F: [0, 300],
            0x11A5: [0, 400],
            0x11A7: [0, 50],
            0x11AF: [0, 600],
        }
    )
    for start, _end in IVGM8K_OPTIONAL_ENERGY_BLOCKS:
        unit.fail_read(start, IllegalDataAddressError())
    monkeypatch.setattr(
        "custom_components.felicity_energy.modbus_provider.acquire_unit",
        lambda hass, ref: unit,
    )
    provider = FelicityModbusProvider(
        MagicMock(),
        make_entry(**{CONF_MODBUS_DEFAULT_PROFILE: IVGM8K_PROFILE.profile_id}),
    )
    ref = replace(
        make_ref(),
        profile=IVGM8K_PROFILE.profile_id,
        device_type=None,
        device_sub_type=None,
    )

    assert provider.capabilities_for(ref).native_energy is True
    energy = await provider.async_get_device_energy(ref)
    assert energy is not None
    assert energy.cumulative is True
    assert energy.solar_kwh == pytest.approx(150.0)
    assert energy.battery_charge_kwh == pytest.approx(20.0)
    assert energy.battery_discharge_kwh == pytest.approx(30.0)
    assert energy.grid_import_kwh == pytest.approx(40.0)
    assert energy.grid_export_kwh == pytest.approx(5.0)
    assert energy.home_kwh == pytest.approx(60.0)

    snapshot = await provider.async_get_snapshot(ref)
    assert snapshot.solar_power_w == pytest.approx(1500.0)
    assert snapshot.solar_energy_kwh is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("home_month_words", "expected_home_month"),
    [
        ([3208, 34765], None),  # corrupt high word on IVGM6K firmware
        ([0, 10804], 1080.4),  # V1.1 0x11F5/0x11F6 u32 month counter
    ],
)
async def test_ivgm6k_day_month_counters_follow_mapping_sheet_v1_1(
    monkeypatch: pytest.MonkeyPatch,
    home_month_words: list[int],
    expected_home_month: float | None,
) -> None:
    """PV day/month come from 0x11B1..; HomeLoad month 0x11F5/0x11F6 is checked."""
    from custom_components.felicity_energy.modbus_profiles import IVGM8K_PROFILE

    connection = MockModbusConnection()
    unit = connection.for_unit(1)
    unit.holding.update(
        {
            0xF800: [IVGM8K_DEVICE_TYPE],
            0xF801: [1],
            0x1100: [3],
            0x110B: [0, 0, 0, 0, 0, 0],
            0x1112: [0, 0, 0, 0, 0, 0],
            0x1128: [0],
            0x1129: [0],
            0x1138: [500],
            0x1173: [0],
            0x1174: [0],
            0x1175: [0],
            0x1120: [0],
            0x1121: [0],
            0x1122: [0],
            0x5104: [0] * 16,
            0xF804: [123, 4567, 8901, 2345, 6789, 18],
            0xF80B: [10],
            # Observed IVGM6K values (0.1 kWh).
            0x11B1: [35],  # PV1 day 3.5
            0x11B2: [0, 1720],  # PV1 month 172.0
            0x11B6: [36],  # PV2 day 3.6
            0x11B7: [0, 1352],  # PV2 month 135.2
            0x11BB: [0],
            0x11BC: [0, 0],
            0x11C0: [0],
            0x11C1: [0, 0],
            0x11C7: [0],
            0x11C8: [0, 1821],  # battery charge month 182.1
            0x11CC: [47],  # battery discharge day 4.7
            0x11CD: [0, 1903],  # battery discharge month 190.3
            0x11DB: [138],  # grid import day 13.8
            0x11DC: [0, 7831],  # grid import month 783.1
            0x11E0: [0],
            0x11E1: [0, 256],  # grid export month 25.6
            0x11F4: [55],  # home load day 5.5
            0x11AF: [0, 50000],  # lifetime Home Load 5000.0 kWh
            0x11F5: home_month_words,
        }
    )
    monkeypatch.setattr(
        "custom_components.felicity_energy.modbus_provider.acquire_unit",
        lambda hass, ref: unit,
    )
    provider = FelicityModbusProvider(
        MagicMock(),
        make_entry(**{CONF_MODBUS_DEFAULT_PROFILE: IVGM8K_PROFILE.profile_id}),
    )
    ref = replace(
        make_ref(),
        profile=IVGM8K_PROFILE.profile_id,
        device_type=None,
        device_sub_type=None,
    )

    energy = await provider.async_get_device_energy(ref)

    assert energy is not None
    assert energy.cumulative is False
    assert energy.solar_kwh == pytest.approx(7.1)
    assert energy.solar_month_kwh == pytest.approx(307.2)
    assert energy.battery_discharge_kwh == pytest.approx(4.7)
    assert energy.battery_charge_month_kwh == pytest.approx(182.1)
    assert energy.grid_import_kwh == pytest.approx(13.8)
    assert energy.grid_import_month_kwh == pytest.approx(783.1)
    assert energy.grid_export_month_kwh == pytest.approx(25.6)
    assert energy.home_kwh == pytest.approx(5.5)
    if expected_home_month is None:
        assert energy.home_month_kwh is None
    else:
        assert energy.home_month_kwh == pytest.approx(expected_home_month)


@pytest.mark.asyncio
async def test_snapshot_and_energy_share_one_register_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One coordinator poll must not read the entire register map twice."""
    unit = MockModbusConnection().for_unit(1)
    unit.holding.update(
        {
            0xF800: [IVGM8K_DEVICE_TYPE],
            0xF801: [1],
            0x1100: [3],
            0x110B: [0] * 6,
            0x1112: [0] * 6,
            0x1128: [0],
            0x1129: [0],
            0x1138: [500],
            0x5104: [0] * 16,
            0xF804: [123, 4567, 8901, 2345, 6789, 18],
            0xF80B: [10],
            0x11B1: [35],  # PV1 day 3.5
            0x11F4: [55],  # home load day 5.5
        }
    )
    calls: list[tuple[int, int]] = []
    original = unit.read_holding_registers

    async def counting_read(address: int, count: int) -> list[int]:
        calls.append((address, count))
        return await original(address, count)

    monkeypatch.setattr(unit, "read_holding_registers", counting_read)
    monkeypatch.setattr(
        "custom_components.felicity_energy.modbus_provider.acquire_unit",
        lambda hass, ref: unit,
    )
    provider = FelicityModbusProvider(
        MagicMock(),
        make_entry(**{CONF_MODBUS_DEFAULT_PROFILE: IVGM8K_PROFILE.profile_id}),
    )
    ref = replace(
        make_ref(),
        profile=IVGM8K_PROFILE.profile_id,
        device_type=None,
        device_sub_type=None,
    )

    await provider.async_get_snapshot(ref)
    reads_after_snapshot = len(calls)
    assert reads_after_snapshot > 0

    energy = await provider.async_get_device_energy(ref)
    assert energy is not None
    assert energy.solar_kwh == pytest.approx(3.5)
    assert energy.home_kwh == pytest.approx(5.5)
    assert len(calls) == reads_after_snapshot

    # Consumed once: a later standalone call reads fresh registers again.
    await provider.async_get_device_energy(ref)
    assert len(calls) > reads_after_snapshot
