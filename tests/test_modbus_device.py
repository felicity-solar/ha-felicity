"""Offline tests for the profile-driven Modbus device model (P2)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import pytest
from modbus_connection.exceptions import (
    IllegalDataAddressError,
    ModbusTimeoutError,
)
from modbus_connection.mock import MockModbusConnection

from custom_components.felicity_energy import modbus_profiles
from custom_components.felicity_energy.modbus_device import (
    FelicityModbusDevice,
    device_class_for_profile,
)
from custom_components.felicity_energy.modbus_profiles import (
    _IVGM8K_FIELDS,
    _IVGM8K_LABELS,
    _IVGM8K_SUMS,
    _IVGM8K_WRITES,
    DEVICE_SUB_TYPE_REGISTER,
    DEVICE_TYPE_REGISTER,
    IVGM8K_DEVICE_TYPE,
    IVGM8K_OPTIONAL_ENERGY_BLOCKS,
    IVGM8K_PROFILE,
    REGISTER_CATALOG,
    SIMULATED_TREX_PROFILE,
    VERIFIED_PROFILES,
    AlarmSpec,
    EnergyBalance,
    IdentitySpec,
    ModbusProfile,
    ModbusProfileError,
    ModbusProfileRegistry,
    ProfileTemplate,
    RegisterCatalog,
    RegisterDefinition,
    RegisterDefinitionSet,
    RegisterSpec,
    UnknownModbusDeviceClassError,
    UnsupportedModbusProfileError,
    WriteSpec,
    device_info_for_serial,
    encode_write_value,
    get_profile,
    is_writable_role,
    role_from_code,
)
from custom_components.felicity_energy.models import FelicityApiError
from custom_components.felicity_energy.open_api import (
    OPERATED_MODE_LABELS,
    WORK_MODE_LABELS,
)


def ascii_words(text: str, length: int) -> list[int]:
    raw = text.encode("ascii")[: length * 2].ljust(length * 2, b"\x00")
    return [int.from_bytes(raw[i : i + 2], "big") for i in range(0, len(raw), 2)]


def make_unit(*, role: int = 2, role_profile: bool = True) -> object:
    connection = MockModbusConnection()
    unit = connection.for_unit(1)
    unit.holding.update(
        {
            100: [1],  # 1 kW solar
            101: [0xFFFF],  # -1 kW battery (signed)
            102: [55],
            103: [2],  # +2 kW grid, positive import
            104: [2],
            105: [0],
            106: [3],
            110: [0xFFF6],  # -1.0 °C
            111: [0x00C8],  # 20.0 °C
            120: [1],  # Charge
            121: [0x6955, 0xB900],  # big word order epoch 1767225600
            200: [1],  # operated mode Charge
            201: [30],
            202: [80],
            204: [role],
            205: ascii_words("SN0001", 16),
            221: ascii_words("T-REX", 8),
            229: ascii_words("1.2.3", 8),
        }
    )
    unit.coil[203] = True
    return unit


def make_device(
    unit: object, profile: ModbusProfile | None = None
) -> FelicityModbusDevice:
    return FelicityModbusDevice(unit, profile=profile or SIMULATED_TREX_PROFILE)


def test_simulated_profile_is_not_in_production_registry() -> None:
    assert SIMULATED_TREX_PROFILE.verified is False
    assert SIMULATED_TREX_PROFILE.supports_writes is False
    with pytest.raises(UnsupportedModbusProfileError):
        get_profile(SIMULATED_TREX_PROFILE.profile_id)
    assert (
        get_profile(SIMULATED_TREX_PROFILE.profile_id, allow_simulated=True)
        is SIMULATED_TREX_PROFILE
    )


def test_profile_helpers_reject_unverified_values() -> None:
    assert role_from_code(SIMULATED_TREX_PROFILE, 2) == "master"
    assert role_from_code(SIMULATED_TREX_PROFILE, 1) == "slave"
    assert role_from_code(SIMULATED_TREX_PROFILE, None) == "unknown"
    assert is_writable_role("standalone") is True
    assert is_writable_role("slave") is False
    assert encode_write_value(SIMULATED_TREX_PROFILE, "operated_mode", "Charge") == 1
    with pytest.raises(FelicityApiError):
        encode_write_value(SIMULATED_TREX_PROFILE, "grid_auto_start_charge_soc", 101)


@pytest.mark.asyncio
async def test_component_is_built_from_profile_and_decodes_snapshot() -> None:
    unit = make_unit()
    device = make_device(unit)

    assert isinstance(device, FelicityModbusDevice)
    assert device.__class__ is device_class_for_profile(SIMULATED_TREX_PROFILE)
    await device.async_update()

    snapshot = device.to_snapshot()
    assert snapshot.source == "modbus"
    assert snapshot.solar_power_w == 1000.0
    assert snapshot.battery_power_w == -1000.0
    assert snapshot.battery_soc == 55.0
    assert snapshot.grid_power_w == 2000.0
    assert snapshot.grid_import_power_w == 2000.0
    assert snapshot.grid_export_power_w == 0.0
    assert snapshot.home_power_w == 3000.0
    assert snapshot.heat_sink_temp_c == pytest.approx(-1.0)
    assert snapshot.ambient_temp_c == pytest.approx(20.0)
    assert snapshot.work_mode == "Charge"
    assert snapshot.last_reported == datetime(2026, 1, 1, tzinfo=UTC)
    assert snapshot.device_sn == "SN0001"
    assert snapshot.device_model == "T-REX"
    assert snapshot.firmware_version == "1.2.3"
    assert device.verified_role() == "master"


@pytest.mark.asyncio
async def test_sentinel_stays_none_and_unknown_label_keeps_raw_code() -> None:
    unit = make_unit()
    unit.holding[102] = [0xFFFF]  # battery SOC sentinel
    unit.holding[120] = [99]  # unknown work-mode code
    device = make_device(unit)
    await device.async_update()

    snapshot = device.to_snapshot()
    assert snapshot.battery_soc is None
    assert snapshot.work_mode == "99"


@pytest.mark.asyncio
async def test_read_plan_does_not_bridge_profile_gaps() -> None:
    unit = make_unit()
    device = make_device(unit)
    await device.async_update()

    events = unit.read_events
    register_reads = [
        event for event in events if event.register_type in {"holding", "input"}
    ]
    assert (100, 7) in {(event.address, event.count) for event in register_reads}
    assert all(
        not (event.address <= 107 <= event.address + event.count - 1)
        for event in register_reads
    )


@pytest.mark.asyncio
async def test_writable_profile_reads_before_write_and_skips_same_value() -> None:
    unit = make_unit()
    profile = replace(
        SIMULATED_TREX_PROFILE,
        profile_id="test_writable",
        verified=True,
        supports_writes=True,
        revision=2,
    )
    device = make_device(unit, profile)
    writes: list[object] = []
    unit.on_write(writes.append)
    await device.async_update()

    assert await device.async_write_setting("operated_mode", "Charge") is False
    assert unit.holding[200] == [1]
    assert writes == []

    assert await device.async_write_setting("operated_mode", "Discharge") is True
    assert unit.holding[200] == 2
    assert len(writes) == 1
    assert writes[0].address == 200


def scaled_writable_profile(revision: int) -> ModbusProfile:
    """Profile whose SOC limit is declared with 0.1 scaling on both sides."""
    fields = dict(SIMULATED_TREX_PROFILE.fields)
    fields["grid_auto_start_charge_soc"] = RegisterSpec(
        201, "u16", scale=0.1, nan=0xFFFF
    )
    writes = dict(SIMULATED_TREX_PROFILE.writes)
    writes["grid_auto_start_charge_soc"] = WriteSpec(
        201, minimum=0, maximum=100, scale=0.1
    )
    return replace(
        SIMULATED_TREX_PROFILE,
        profile_id=f"test_scaled_{revision}",
        verified=True,
        supports_writes=True,
        revision=revision,
        fields=fields,
        writes=writes,
    )


@pytest.mark.asyncio
async def test_scaled_write_is_not_scaled_twice() -> None:
    unit = make_unit()
    profile = scaled_writable_profile(20)
    device = make_device(unit, profile)
    await device.async_update()

    # 30.0 % is 300 on the wire; a second scaling would store 3000.
    assert await device.async_write_setting("grid_auto_start_charge_soc", 30.0) is True
    assert unit.holding[201] == 300


@pytest.mark.asyncio
async def test_raw_write_skips_engineering_conversion() -> None:
    unit = make_unit()
    profile = scaled_writable_profile(21)
    device = make_device(unit, profile)
    await device.async_update()

    await device.async_write_raw("grid_auto_start_charge_soc", 555)
    assert unit.holding[201] == 555


@pytest.mark.asyncio
async def test_slave_role_never_writes() -> None:
    unit = make_unit(role=1)
    profile = replace(
        SIMULATED_TREX_PROFILE,
        profile_id="test_slave_role",
        verified=True,
        supports_writes=True,
        revision=3,
    )
    device = make_device(unit, profile)
    await device.async_update()

    with pytest.raises(FelicityApiError, match="not verified"):
        await device.async_write_setting("operated_mode", "Discharge")
    assert unit.holding[200] == [1]


@pytest.mark.asyncio
async def test_alarm_bits_become_warnings() -> None:
    unit = make_unit()
    unit.holding[130] = [0b0011]
    profile = replace(
        SIMULATED_TREX_PROFILE,
        profile_id="test_alarms",
        revision=4,
        fields={
            **SIMULATED_TREX_PROFILE.fields,
            "_alarm_bits": RegisterSpec(130, "u16", nan=0xFFFF),
        },
        alarms=AlarmSpec(
            RegisterSpec(130, "u16", nan=0xFFFF),
            labels={0: "Grid fault", 1: "Battery alarm"},
        ),
        read_blocks=(*SIMULATED_TREX_PROFILE.read_blocks, (130, 130)),
    )
    device = make_device(unit, profile)
    await device.async_update()

    snapshot = device.to_snapshot()
    assert snapshot.warnings_available is True
    assert [warning.name for warning in snapshot.warnings] == [
        "Grid fault",
        "Battery alarm",
    ]


def test_identity_is_required_for_writes() -> None:
    with pytest.raises(FelicityApiError, match="role register"):
        ModbusProfile(
            profile_id="bad_writes",
            verified=True,
            source="test",
            writes={"operated_mode": WriteSpec(200)},
            supports_writes=True,
        )


def test_field_outside_read_blocks_is_rejected() -> None:
    with pytest.raises(ModbusProfileError, match="outside read_blocks"):
        ModbusProfile(
            profile_id="bad_blocks",
            verified=True,
            source="pytest",
            fields={"battery_soc": RegisterSpec(500, "u16")},
            read_blocks=((100, 106),),
        )


def test_custom_test_profiles_are_isolated() -> None:
    identity = IdentitySpec(role=RegisterSpec(204, "u16"), role_codes={2: "master"})
    profile = ModbusProfile(
        profile_id="custom_test",
        verified=True,
        source="pytest",
        identity=identity,
    )
    assert profile.identity.role_codes == {2: "master"}


def make_ivgm8k_unit() -> object:
    """Serve the registers the verified IVGM8K profile declares."""
    connection = MockModbusConnection()
    unit = connection.for_unit(1)
    unit.holding.update(
        {
            0xF800: [IVGM8K_DEVICE_TYPE],
            0xF801: [1],
            0x1100: [3],
            # No active warnings or faults; the registers were read.
            0x110B: [0, 0, 0, 0, 0, 0],
            0x1112: [0, 0, 0, 0, 0, 0],
            # Synthetic collector serial 090101230000000001, NUL padded to 16 words.
            0x5104: [
                0x3039,
                0x3031,
                0x3031,
                0x3233,
                0x3030,
                0x3030,
                0x3030,
                0x3030,
                0x3031,
                0,
                0,
                0,
                0,
                0,
                0,
                0,
            ],
            # Customer V6.04 charge settings (writable via the verified profile).
            0x2117: [1900],  # 190.0 A
            0x2118: [1000],  # 100.0 A
            0x2120: [20],
            0x2121: [95],
            0x2122: [10],
            0x2123: [90],
            0x2144: [5],
            0x1128: [1000],
            0x1129: [500],
            0x1131: [0xFC18],  # -1000 W, signed
            0x1138: [455],  # battery 1 SOC: 45.5 %
            0x113B: [601],  # battery 2 SOC: 60.1 %
            0x1144: [42],  # heat sink probe A: 42 C
            0x1145: [38],  # heat sink probe B: 38 C
            0x1146: [27],  # ambient: 27 C
            0x1173: [1200],
            0x1174: [0xFED4],  # -300 W, signed
            0x1175: [100],  # grid C: 100 W
            0x1120: [500],  # household load A: 500 W
            0x1121: [400],  # household load B: 400 W
            0x1122: [300],  # household load C: 300 W
            0x1195: [0x0000, 0x04D2],  # 123.4 kWh
            0x1197: [0x0000, 0x0000],
            0x119D: [0x0000, 0x03E8],  # 100.0 kWh charged
            0x119F: [0x0000, 0x01F4],  # 50.0 kWh discharged
            0x11A5: [0x0000, 0x07D0],  # 200.0 kWh bought
            0x11A7: [0x0000, 0x0014],  # 2.0 kWh sold
            0x11AF: [0x0000, 0xC350],  # legacy 5000.0 kWh household total
            # Day and month energy counters (0.1 kWh), mapping sheet V1.1.
            0x11B1: [1234],  # PV1 day: 123.4 kWh
            0x11B2: [0x0000, 0x4E20],  # PV1 month: 2000.0 kWh
            0x11B6: [0],
            0x11B7: [0x0000, 0x0000],
            0x11BB: [0],
            0x11BC: [0x0000, 0x0000],
            0x11C0: [0],
            0x11C1: [0x0000, 0x0000],
            0x11C7: [1000],  # battery charge day: 100.0 kWh
            0x11C8: [0x0000, 0x2710],  # battery charge month: 1000.0 kWh
            0x11CC: [500],  # battery discharge day: 50.0 kWh
            0x11CD: [0x0000, 0x1388],  # battery discharge month: 500.0 kWh
            0x11DB: [2000],  # grid import day: 200.0 kWh
            0x11DC: [0x0000, 0x7530],  # grid import month: 3000.0 kWh
            0x11E0: [20],  # grid export day: 2.0 kWh
            0x11E1: [0x0000, 0x03E8],  # grid export month: 100.0 kWh
            0x11F4: [3100],  # home load day: 310.0 kWh
            0x11F5: [0x0000, 0x186A],  # home load month: 625.0 kWh
            0xF804: [123, 4567, 8901, 2345, 6789, 18],  # SN 012345678901234567
            0xF80B: [10],  # firmwareVersion
            0xF80C: [100],  # fwVersion fallback
        }
    )
    return unit


def test_ivgm8k_is_the_verified_profile() -> None:
    assert set(VERIFIED_PROFILES) == {IVGM8K_PROFILE.profile_id}
    assert IVGM8K_PROFILE.verified is True
    assert IVGM8K_PROFILE.native_energy is True
    assert IVGM8K_PROFILE.supports_writes is True
    assert set(IVGM8K_PROFILE.writes) == {
        "operated_mode",
        "grid_auto_start_charge_soc",
        "grid_auto_exit_charge_soc",
        "gen_auto_start_charge_soc",
        "gen_auto_exit_charge_soc",
        "battery_max_charged_current",
        "battery_max_discharge_current",
    }
    assert IVGM8K_PROFILE.writes["operated_mode"].address == 0x2144
    assert IVGM8K_PROFILE.writes["operated_mode"].labels == OPERATED_MODE_LABELS
    assert IVGM8K_PROFILE.writes["battery_max_charged_current"].address == 0x2117
    assert IVGM8K_PROFILE.writes["battery_max_charged_current"].scale == 0.1
    assert IVGM8K_PROFILE.writes["battery_max_charged_current"].maximum == 190
    assert IVGM8K_PROFILE.writes["grid_auto_start_charge_soc"].address == 0x2120
    assert get_profile(IVGM8K_PROFILE.profile_id) is IVGM8K_PROFILE
    # The 8K document has no role register; the verified profile declares the
    # directly connected single-unit role instead of accepting unknown roles.
    device = FelicityModbusDevice(make_ivgm8k_unit(), profile=IVGM8K_PROFILE)
    assert device.verified_role() == "standalone"


def test_ivgm8k_base_table_preserves_the_previous_profile() -> None:
    """The major table is the old verified map plus class identity registers."""
    profile = get_profile(IVGM8K_PROFILE.profile_id)
    assert profile.fields == _IVGM8K_FIELDS
    assert profile.labels == _IVGM8K_LABELS
    assert profile.writes == _IVGM8K_WRITES
    assert profile.sums == _IVGM8K_SUMS
    assert profile.native_energy is True
    assert profile.supports_writes is True
    assert profile.identity.role is None
    assert profile.identity.model is None
    assert profile.identity.default_role == "standalone"

    previous_blocks = {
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
        (0xF804, 0xF809),
        (0xF80B, 0xF80C),
    }
    assert previous_blocks <= set(profile.read_blocks)
    assert set(profile.read_blocks) - previous_blocks == {
        (0xF800, 0xF801),
        *IVGM8K_OPTIONAL_ENERGY_BLOCKS,
    }


def test_register_catalog_variant_replaces_parent_at_same_address() -> None:
    parent_spec = RegisterSpec(0x1138, "u16", scale=0.1, unit="%")
    child_spec = RegisterSpec(0x1138, "u16", scale=0.2, unit="%")
    key = (parent_spec.space, parent_spec.address)
    base = RegisterDefinitionSet({key: RegisterDefinition("battery_soc", parent_spec)})
    variant = RegisterDefinitionSet(
        {key: RegisterDefinition("battery_soc_variant", child_spec)}
    )
    catalog = RegisterCatalog({0x151: base}, {(0x151, 0x7): variant})

    resolved = catalog.resolve(0x151, 0x7)

    assert list(resolved.definitions) == [key]
    assert resolved.definitions[key].name == "battery_soc_variant"
    assert resolved.definitions[key].spec.scale == 0.2
    assert base.definitions[key].name == "battery_soc"

    template = ProfileTemplate(
        profile_id="overlay_test",
        verified=True,
        source="pytest",
        major=0x151,
    )
    registry = ModbusProfileRegistry({"overlay_test": template}, catalog)
    profile = registry.profile("overlay_test", major=0x151, minor=0x7)
    assert profile.fields == {"battery_soc_variant": child_spec}


def test_register_catalog_rejects_partial_overlap() -> None:
    base = RegisterDefinitionSet(
        {("holding", 0x1195): RegisterDefinition("energy", RegisterSpec(0x1195, "u32"))}
    )
    variant = RegisterDefinitionSet(
        {("holding", 0x1196): RegisterDefinition("half", RegisterSpec(0x1196, "u16"))}
    )
    catalog = RegisterCatalog({0x151: base}, {(0x151, 0x2): variant})

    with pytest.raises(ModbusProfileError, match="partially overlaps"):
        catalog.resolve(0x151, 0x2)


@pytest.mark.asyncio
async def test_ivgm8k_major_and_subtype_drive_register_lookup() -> None:
    assert DEVICE_TYPE_REGISTER == 0xF800
    assert DEVICE_SUB_TYPE_REGISTER == 0xF801
    profile = get_profile(IVGM8K_PROFILE.profile_id)
    assert profile.identity.device_type is not None
    assert profile.identity.device_sub_type is not None
    assert profile.identity.device_type.address == DEVICE_TYPE_REGISTER
    assert profile.identity.device_sub_type.address == DEVICE_SUB_TYPE_REGISTER
    assert (0xF800, 0xF801) in profile.read_blocks
    assert (
        REGISTER_CATALOG.resolve(IVGM8K_DEVICE_TYPE)
        .definitions[("holding", DEVICE_TYPE_REGISTER)]
        .name
        == "_device_type_id"
    )

    device = FelicityModbusDevice(make_ivgm8k_unit(), profile=profile)
    await device.async_update()
    assert device.device_class_codes() == (IVGM8K_DEVICE_TYPE, 1)

    resolved = get_profile(
        profile.profile_id, device_type=IVGM8K_DEVICE_TYPE, device_sub_type=1
    )
    assert resolved.fields == profile.fields
    with pytest.raises(UnknownModbusDeviceClassError):
        get_profile(profile.profile_id, device_type=0x152)


@pytest.mark.asyncio
async def test_ivgm8k_writes_read_first_scale_and_skip_same_value() -> None:
    unit = make_ivgm8k_unit()
    device = FelicityModbusDevice(unit, profile=IVGM8K_PROFILE)
    await device.async_update()
    writes: list[object] = []
    unit.on_write(writes.append)

    # Same value as reported: no write and no write event.
    assert await device.async_write_setting("grid_auto_start_charge_soc", 20) is False
    assert writes == []

    assert await device.async_write_setting("grid_auto_start_charge_soc", 45) is True
    assert unit.holding[0x2120] == 45

    # Current is scaled by 0.1 A; 150 A is written as raw 1500, not 150.
    assert (
        await device.async_write_setting("battery_max_charged_current", 150.0) is True
    )
    assert unit.holding[0x2117] == 1500

    assert (
        await device.async_write_setting("operated_mode", "Zero Export To CT") is True
    )
    assert unit.holding[0x2144] == 2

    with pytest.raises(FelicityApiError):
        await device.async_write_setting("battery_max_charged_current", 191)


@pytest.mark.asyncio
async def test_ivgm8k_reads_phases_sums_and_native_energy() -> None:
    device = FelicityModbusDevice(make_ivgm8k_unit(), profile=IVGM8K_PROFILE)
    await device.async_update()

    snapshot = device.to_snapshot()
    assert snapshot.solar_power_w == 1500
    assert snapshot.grid_power_w == 1000  # 1200 W - 300 W + 100 W
    assert snapshot.home_power_w == 1200
    assert snapshot.battery_power_w == -1000
    assert snapshot.battery_soc == 45.5
    assert snapshot.heat_sink_temp_c == 42
    assert snapshot.ambient_temp_c == 27
    assert snapshot.solar_energy_kwh == 123.4
    assert snapshot.grid_import_energy_kwh == 200.0
    assert snapshot.grid_export_energy_kwh == 2.0
    assert snapshot.battery_charge_energy_kwh == 100.0
    assert snapshot.battery_discharge_energy_kwh == 50.0
    # Day counters come from the 0x11B1..0x11F4 register map; home consumption
    # is read from 0x11F4, not derived from the other counters.  The HomeLoad
    # month comes from 0x11F5/0x11F6 after plausibility validation.
    assert snapshot.home_energy_kwh == pytest.approx(310.0)
    assert snapshot.solar_energy_month_kwh == pytest.approx(2000.0)
    assert snapshot.grid_import_energy_month_kwh == pytest.approx(3000.0)
    assert snapshot.grid_export_energy_month_kwh == pytest.approx(100.0)
    assert snapshot.battery_charge_energy_month_kwh == pytest.approx(1000.0)
    assert snapshot.battery_discharge_energy_month_kwh == pytest.approx(500.0)
    assert snapshot.home_energy_month_kwh == pytest.approx(625.0)
    assert snapshot.device_sn == "012345678901234567"
    assert snapshot.collector_sn == "090101230000000001"
    assert snapshot.operated_mode == 5
    assert snapshot.grid_auto_start_charge_soc == 20
    assert snapshot.grid_auto_exit_charge_soc == 95
    assert snapshot.gen_auto_start_charge_soc == 10
    assert snapshot.gen_auto_exit_charge_soc == 90
    assert snapshot.battery_max_charged_current == 190.0
    assert snapshot.battery_max_discharge_current == 100.0
    assert snapshot.device_status == "normal"
    assert snapshot.firmware_version == "10"
    # No verified serial-prefix entry yet: no model or power is invented.
    assert snapshot.device_model is None
    assert snapshot.rated_power_kwp is None


@pytest.mark.asyncio
async def test_corrupt_home_month_register_is_rejected() -> None:
    unit = make_ivgm8k_unit()
    unit.holding[0x11F5] = [3208, 34765]  # 21,027,419.3 kWh
    unit.holding[0x11AF] = [14252, 21587]  # 93,404,065.9 kWh
    device = FelicityModbusDevice(unit, profile=IVGM8K_PROFILE)
    await device.async_update()

    snapshot = device.to_snapshot()
    assert snapshot.home_energy_month_kwh is None
    assert snapshot.home_total_energy_kwh is None


@pytest.mark.asyncio
async def test_ivgm8k_soc_falls_back_to_battery_two() -> None:
    device = FelicityModbusDevice(make_ivgm8k_unit(), profile=IVGM8K_PROFILE)
    await device.async_update()
    device.battery_soc = None

    assert device.to_snapshot().battery_soc == pytest.approx(60.1)


@pytest.mark.asyncio
async def test_ivgm8k_collector_serial_is_none_when_registers_are_empty() -> None:
    unit = make_ivgm8k_unit()
    unit.holding[0x5104] = [0] * 16
    device = FelicityModbusDevice(unit, profile=IVGM8K_PROFILE)
    await device.async_update()

    assert device.to_snapshot().collector_sn is None


@pytest.mark.asyncio
async def test_ivgm8k_collector_serial_rejects_non_digits() -> None:
    unit = make_ivgm8k_unit()
    unit.holding[0x5104][0] = 0x303A  # "0:" instead of "09"
    device = FelicityModbusDevice(unit, profile=IVGM8K_PROFILE)
    await device.async_update()

    assert device.to_snapshot().collector_sn is None


@pytest.mark.asyncio
async def test_ivgm8k_charge_settings_keep_real_zero_values() -> None:
    unit = make_ivgm8k_unit()
    for address in (0x2117, 0x2118, 0x2120, 0x2121, 0x2122, 0x2123, 0x2144):
        unit.holding[address] = [0]
    device = FelicityModbusDevice(unit, profile=IVGM8K_PROFILE)
    await device.async_update()

    snapshot = device.to_snapshot()
    for field in (
        "battery_max_charged_current",
        "battery_max_discharge_current",
        "grid_auto_start_charge_soc",
        "grid_auto_exit_charge_soc",
        "gen_auto_start_charge_soc",
        "gen_auto_exit_charge_soc",
        "operated_mode",
    ):
        assert getattr(snapshot, field) == 0, field


@pytest.mark.asyncio
async def test_ivgm8k_heat_sink_temperature_uses_the_hotter_probe() -> None:
    unit = make_ivgm8k_unit()
    unit.holding[0x1144] = [0xFFF6]  # -10 C
    unit.holding[0x1145] = [20]  # 20 C
    device = FelicityModbusDevice(unit, profile=IVGM8K_PROFILE)
    await device.async_update()

    assert device.to_snapshot().heat_sink_temp_c == pytest.approx(20.0)


@pytest.mark.asyncio
async def test_ivgm8k_heat_sink_temperature_needs_both_probes() -> None:
    device = FelicityModbusDevice(make_ivgm8k_unit(), profile=IVGM8K_PROFILE)
    await device.async_update()
    device.heat_sink_temp_b = None

    assert device.to_snapshot().heat_sink_temp_c is None


@pytest.mark.asyncio
async def test_ivgm8k_fault_code_uses_bit_position_across_words() -> None:
    unit = make_ivgm8k_unit()
    unit.holding[0x1117] = [1]  # last register, bit 0 => code 81
    device = FelicityModbusDevice(unit, profile=IVGM8K_PROFILE)
    await device.async_update()

    snapshot = device.to_snapshot()
    assert snapshot.warnings_available is True
    assert len(snapshot.warnings) == 1
    assert snapshot.warnings[0].kind == "F"
    assert snapshot.warnings[0].code == "81"


@pytest.mark.asyncio
async def test_ivgm8k_fault_and_warning_are_reported_together() -> None:
    unit = make_ivgm8k_unit()
    unit.holding[0x110B] = [0x6, 0, 0, 0, 0, 0]  # warning code 02
    unit.holding[0x1112] = [0, 0x4, 0, 0, 0, 0]  # fault code 19
    device = FelicityModbusDevice(unit, profile=IVGM8K_PROFILE)
    await device.async_update()

    warnings = device.to_snapshot().warnings
    assert [(item.kind, item.code) for item in warnings] == [("F", "19"), ("W", "02")]


@pytest.mark.asyncio
async def test_ivgm8k_warning_code_without_a_fault() -> None:
    unit = make_ivgm8k_unit()
    unit.holding[0x110B] = [0x6, 0, 0, 0, 0, 0]  # lowest set bit is 1 => 02
    device = FelicityModbusDevice(unit, profile=IVGM8K_PROFILE)
    await device.async_update()

    warnings = device.to_snapshot().warnings
    assert len(warnings) == 1
    assert warnings[0].kind == "W"
    assert warnings[0].code == "02"


@pytest.mark.asyncio
async def test_ivgm8k_firmware_falls_back_to_fw_version() -> None:
    device = FelicityModbusDevice(make_ivgm8k_unit(), profile=IVGM8K_PROFILE)
    await device.async_update()
    device.firmware_version = None

    assert device.to_snapshot().firmware_version == "100"


@pytest.mark.asyncio
async def test_serial_prefix_supplies_model_and_rated_power(monkeypatch) -> None:
    monkeypatch.setattr(
        modbus_profiles,
        "SERIAL_PREFIX_INFO",
        {"0123456789": ("TEST-8K", 8.0)},
    )
    device = FelicityModbusDevice(make_ivgm8k_unit(), profile=IVGM8K_PROFILE)
    await device.async_update()

    snapshot = device.to_snapshot()
    assert snapshot.device_model == "TEST-8K"
    assert snapshot.rated_power_kwp == 8.0


def test_confirmed_serial_prefix_lookup() -> None:
    # The customer export data/product_model.csv is the single source.
    assert device_info_for_serial("12070800480000000001") == (
        "IVGM8KLP2G1-US",
        8.0,
    )
    assert device_info_for_serial("1207080048") == ("IVGM8KLP2G1-US", 8.0)
    assert device_info_for_serial("01354820250000000001") == (
        "T-REX-50KHP3G01",
        50.0,
    )
    assert device_info_for_serial("1302000299") == ("IVGM29.9KHP3G2", 29.9)
    assert device_info_for_serial("99999999990000000000") == (None, None)
    assert device_info_for_serial("120708004") == (None, None)
    assert device_info_for_serial(None) == (None, None)


def test_product_model_csv_loader_skips_unusable_rows(tmp_path) -> None:
    csv_path = tmp_path / "product_model.csv"
    csv_path.write_text(
        '"product_code","device_model","nameplate_rated_power"\n'
        '"1234567890","TEST-1K","1kW"\n'
        '"1234567891","TEST-2K","not a power"\n'
        '"bad-code","TEST-3K","3kW"\n'
        '"1234567892","","4kW"\n',
        encoding="utf-8",
    )

    info = modbus_profiles._load_serial_prefix_info(csv_path)

    assert info == {"1234567890": ("TEST-1K", 1.0)}


@pytest.mark.asyncio
async def test_ivgm8k_known_prefix_reports_model_and_power() -> None:
    unit = make_ivgm8k_unit()
    # Synthetic suffix with the confirmed prefix 1207080048.
    unit.holding[0xF804] = [1207, 800, 4800, 0, 0, 18]
    device = FelicityModbusDevice(unit, profile=IVGM8K_PROFILE)
    await device.async_update()

    snapshot = device.to_snapshot()
    assert snapshot.device_model == "IVGM8KLP2G1-US"
    assert snapshot.rated_power_kwp == 8.0


@pytest.mark.asyncio
async def test_ivgm8k_work_mode_uses_vendor_labels() -> None:
    unit = make_ivgm8k_unit()  # 0x1100 = 3
    device = FelicityModbusDevice(unit, profile=IVGM8K_PROFILE)

    await device.async_update()
    assert device.to_snapshot().work_mode == WORK_MODE_LABELS[3]

    unit.holding[0x1100] = [7]
    await device.async_update()
    assert device.to_snapshot().work_mode == WORK_MODE_LABELS[7]

    # A code outside the vendor enum stays factual instead of being renamed.
    unit.holding[0x1100] = [99]
    await device.async_update()
    assert device.to_snapshot().work_mode == "99"


@pytest.mark.asyncio
async def test_ivgm8k_last_reported_is_the_read_time() -> None:
    """Without a device timestamp the snapshot uses the successful read time."""
    device = FelicityModbusDevice(make_ivgm8k_unit(), profile=IVGM8K_PROFILE)
    before = datetime.now(UTC)

    await device.async_update()
    reported = device.to_snapshot().last_reported

    after = datetime.now(UTC)
    assert reported is not None
    assert before <= reported <= after


@pytest.mark.parametrize(
    "words",
    (
        [123, 4567, 8901, 2345, 6789, 0],  # no significant digits
        [123, 4567, 8901, 2345, 6789, 21],  # longer than five groups
        [123, 4567, 10000, 2345, 6789, 18],  # group outside four digits
    ),
)
@pytest.mark.asyncio
async def test_ivgm8k_invalid_serial_registers_are_unknown(
    words: list[int],
) -> None:
    unit = make_ivgm8k_unit()
    unit.holding[0xF804] = words
    device = FelicityModbusDevice(unit, profile=IVGM8K_PROFILE)
    await device.async_update()

    # A malformed identity must never become a plausible serial number.
    assert device.to_snapshot().device_sn is None


def test_sum_must_reference_declared_fields() -> None:
    with pytest.raises(ModbusProfileError, match="undeclared fields"):
        replace(IVGM8K_PROFILE, sums={"solar_power_w": ("pv1_power_w", "pv9")})


def test_sum_must_not_shadow_a_register_field() -> None:
    with pytest.raises(ModbusProfileError, match="collides"):
        replace(IVGM8K_PROFILE, sums={"pv1_power_w": ("pv2_power_w",)})


def test_home_energy_is_unknown_without_a_reading() -> None:
    """Nothing answered yet: home consumption must not fall back to zero."""
    device = FelicityModbusDevice(make_ivgm8k_unit(), profile=IVGM8K_PROFILE)
    assert device.to_snapshot().home_energy_kwh is None


@pytest.mark.asyncio
async def test_home_energy_is_read_from_its_register_not_derived() -> None:
    device = FelicityModbusDevice(make_ivgm8k_unit(), profile=IVGM8K_PROFILE)
    await device.async_update()

    # The other counters balance to 271.4 kWh; the snapshot must report the
    # 0x11F4 register (310.0 kWh) instead.
    assert device.to_snapshot().home_energy_kwh == pytest.approx(310.0)


@pytest.mark.asyncio
async def test_home_energy_register_zero_is_a_real_zero() -> None:
    unit = make_ivgm8k_unit()
    unit.holding[0x11F4] = [0x0000]
    device = FelicityModbusDevice(unit, profile=IVGM8K_PROFILE)
    await device.async_update()

    assert device.to_snapshot().home_energy_kwh == 0.0


def test_balance_must_reference_declared_fields() -> None:
    with pytest.raises(ModbusProfileError, match="undeclared fields"):
        replace(
            IVGM8K_PROFILE,
            balances={
                "synthetic_home_energy": EnergyBalance(
                    add=("solar_energy_kwh", "ghost")
                )
            },
        )


def test_balance_must_not_shadow_a_sum() -> None:
    with pytest.raises(ModbusProfileError, match="collides"):
        replace(
            IVGM8K_PROFILE,
            balances={
                "solar_energy_kwh": EnergyBalance(add=("grid_import_energy_kwh",))
            },
        )


@pytest.mark.asyncio
async def test_optional_day_month_blocks_are_dropped_when_refused() -> None:
    """A device that rejects 0x11B1 etc. still polls its base registers."""
    unit = make_ivgm8k_unit()
    for start, _end in IVGM8K_OPTIONAL_ENERGY_BLOCKS:
        unit.fail_read(start, IllegalDataAddressError())
    device = FelicityModbusDevice(unit, profile=IVGM8K_PROFILE)

    await device.async_update()

    snapshot = device.to_snapshot()
    assert device.native_day_energy is False
    assert snapshot.solar_power_w == pytest.approx(1500.0)
    assert snapshot.solar_energy_kwh is None
    assert snapshot.solar_energy_month_kwh is None
    assert snapshot.home_energy_kwh is None
    assert snapshot.home_energy_month_kwh is None

    # The probe runs once; later polls never request the rejected blocks.
    unit.read_events.clear()
    await device.async_update()
    rejected_starts = {start for start, _ in IVGM8K_OPTIONAL_ENERGY_BLOCKS}
    assert all(event.address not in rejected_starts for event in unit.read_events)


@pytest.mark.asyncio
async def test_partially_supported_day_month_blocks_keep_other_channels() -> None:
    """Refusing PV3/PV4 does not hide PV1/PV2 day and month counters."""
    unit = make_ivgm8k_unit()
    unit.fail_read(0x11BB, IllegalDataAddressError())
    unit.fail_read(0x11C0, IllegalDataAddressError())
    device = FelicityModbusDevice(unit, profile=IVGM8K_PROFILE)

    await device.async_update()

    snapshot = device.to_snapshot()
    assert device.native_day_energy is True
    assert snapshot.solar_energy_kwh == pytest.approx(123.4)
    assert snapshot.solar_energy_month_kwh == pytest.approx(2000.0)
    assert snapshot.home_energy_kwh == pytest.approx(310.0)
    assert device._raw("pv3_day_gen_kwh") is None
    assert device._raw("pv4_day_gen_kwh") is None


@pytest.mark.asyncio
async def test_optional_block_probe_does_not_swallow_timeout() -> None:
    unit = make_ivgm8k_unit()
    unit.fail_read(0x11B1, ModbusTimeoutError("timeout"))
    device = FelicityModbusDevice(unit, profile=IVGM8K_PROFILE)

    with pytest.raises(ModbusTimeoutError):
        await device.async_update()
