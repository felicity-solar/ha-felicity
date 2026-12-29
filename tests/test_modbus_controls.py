"""End-to-end control tests for a local Modbus TCP entry."""

from __future__ import annotations

from datetime import timedelta

import pytest
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from modbus_connection.mock import MockModbusConnection
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.felicity_energy.const import (
    AUTH_MODE_MODBUS,
    CONF_AUTH_MODE,
    CONF_MODBUS_DEVICE_NAME,
    CONF_MODBUS_HOST,
    CONF_MODBUS_PORT,
    CONF_MODBUS_PROFILE,
    CONF_MODBUS_UNIT_ID,
    CONF_PLANT_ID,
    DOMAIN,
    SUBENTRY_MODBUS_DEVICE,
    SUBENTRY_PLANT,
)
from custom_components.felicity_energy.modbus_profiles import IVGM8K_PROFILE


def make_ivgm8k_unit() -> object:
    """Registers the verified IVGM8K profile reads."""
    connection = MockModbusConnection()
    unit = connection.for_unit(1)
    unit.holding.update(
        {
            0x1100: [3],
            0x110B: [0, 0, 0, 0, 0, 0],
            0x1112: [0, 0, 0, 0, 0, 0],
            0x1120: [500],
            0x1121: [400],
            0x1122: [300],
            0x1128: [1000],
            0x1129: [500],
            0x1131: [0xFC18],
            0x1138: [455],
            0x113B: [601],
            0x1144: [42],
            0x1145: [38],
            0x1146: [27],
            0x1173: [1200],
            0x1174: [0xFED4],
            0x1175: [100],
            0x1195: [0, 1234],
            0x1197: [0, 0],
            0x119D: [0, 1000],
            0x119F: [0, 500],
            0x11A5: [0, 2000],
            0x11A7: [0, 20],
            0x11AF: [0, 3100],
            0x2117: [1900],
            0x2118: [1000],
            0x2120: [20],
            0x2121: [95],
            0x2122: [10],
            0x2123: [90],
            0x2144: [2],
            0x5104: [0x3039, 0x3031, 0x3031, 0x3233, 0x3030, 0x3030]
            + [0x3030, 0x3030, 0x3031]
            + [0] * 7,
            0xF804: [123, 4567, 8901, 2345, 6789, 18],
            0xF80B: [10],
            0xF80C: [100],
        }
    )
    return unit


async def _setup_tcp_entry(hass, unit):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Felicity TCP",
        data={CONF_AUTH_MODE: AUTH_MODE_MODBUS},
        options={},
        version=5,
        unique_id="modbus|tcp|192.0.2.10:502|1",
        subentries_data=[
            {
                "subentry_type": SUBENTRY_PLANT,
                "data": {CONF_PLANT_ID: "tcp-1", "plant_name": "TCP plant"},
                "title": "TCP plant",
                "unique_id": "tcp-1",
            },
            {
                "subentry_type": SUBENTRY_MODBUS_DEVICE,
                "data": {
                    CONF_PLANT_ID: "tcp-1",
                    CONF_MODBUS_HOST: "192.0.2.10",
                    CONF_MODBUS_PORT: 502,
                    CONF_MODBUS_UNIT_ID: 1,
                    CONF_MODBUS_PROFILE: IVGM8K_PROFILE.profile_id,
                    CONF_MODBUS_DEVICE_NAME: "IVGM8K",
                    "device_model": "IVGM8K",
                },
                "title": "IVGM8K",
                "unique_id": "modbus|192.0.2.10|502|unit|1",
            },
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


@pytest.fixture
def modbus_unit(monkeypatch: pytest.MonkeyPatch) -> object:
    unit = make_ivgm8k_unit()

    async def _get_unit(self, host, port, unit_id):
        return unit

    monkeypatch.setattr(
        "custom_components.felicity_energy.modbus_tcp_link.TcpUnitPool.async_get_unit",
        _get_unit,
    )
    return unit


def _device_subentry_id(entry: MockConfigEntry) -> str:
    return next(
        subentry_id
        for subentry_id, subentry in entry.subentries.items()
        if subentry.subentry_type == SUBENTRY_MODBUS_DEVICE
    )


def _entity_id(hass, entry: MockConfigEntry, platform: str, suffix: str) -> str:
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id(
        platform, DOMAIN, f"{_device_subentry_id(entry)}_{suffix}"
    )
    assert entity_id is not None, (platform, suffix)
    return entity_id


async def _fire_read_back(hass) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=31))
    await hass.async_block_till_done()


@pytest.mark.asyncio
async def test_tcp_controls_create_cloud_entities_and_write_with_read_back(
    hass, modbus_unit
) -> None:
    entry = await _setup_tcp_entry(hass, modbus_unit)

    select_id = _entity_id(hass, entry, "select", "select_operated_mode")
    number_ids = {
        key: _entity_id(hass, entry, "number", f"number_{key}")
        for key in (
            "grid_auto_start_charge_soc",
            "grid_auto_exit_charge_soc",
            "gen_auto_start_charge_soc",
            "gen_auto_exit_charge_soc",
            "battery_max_charged_current",
            "battery_max_discharge_current",
        )
    }
    assert hass.states.get(select_id).state == "Zero Export To CT"
    start_id = number_ids["grid_auto_start_charge_soc"]
    assert float(hass.states.get(start_id).state) == 20.0

    unit_writes = []
    modbus_unit.on_write(unit_writes.append)
    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": start_id, "value": 45},
        blocking=True,
    )
    assert modbus_unit.holding[0x2120] == 45
    # No optimistic state: the entity still shows the last reported value.
    assert float(hass.states.get(start_id).state) == 20.0

    await _fire_read_back(hass)
    assert float(hass.states.get(start_id).state) == 45.0


@pytest.mark.asyncio
async def test_tcp_select_writes_mode_and_reads_it_back(hass, modbus_unit) -> None:
    entry = await _setup_tcp_entry(hass, modbus_unit)
    select_id = _entity_id(hass, entry, "select", "select_operated_mode")

    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": select_id, "option": "Selling First"},
        blocking=True,
    )
    assert modbus_unit.holding[0x2144] == 0
    assert hass.states.get(select_id).state == "Zero Export To CT"

    await _fire_read_back(hass)
    assert hass.states.get(select_id).state == "Selling First"


@pytest.mark.asyncio
async def test_tcp_set_settings_service_writes_changed_fields_once(
    hass, modbus_unit
) -> None:
    entry = await _setup_tcp_entry(hass, modbus_unit)
    device_key = _device_subentry_id(entry)
    unit_writes = []
    modbus_unit.on_write(unit_writes.append)

    response = await hass.services.async_call(
        DOMAIN,
        "set_settings",
        {
            "entry_id": entry.entry_id,
            "device_key": device_key,
            "settings": {
                "grid_auto_start_charge_soc": 30,
                "grid_auto_exit_charge_soc": 80,
                "battery_max_charged_current": 150.0,
            },
        },
        blocking=True,
        return_response=True,
    )
    assert response["changed"] == [
        "battery_max_charged_current",
        "grid_auto_exit_charge_soc",
        "grid_auto_start_charge_soc",
    ]
    assert modbus_unit.holding[0x2120] == 30
    assert modbus_unit.holding[0x2121] == 80
    assert modbus_unit.holding[0x2117] == 1500
    assert len(unit_writes) == 3

    # Same values again: read first, no POST and no extra write slot.
    response = await hass.services.async_call(
        DOMAIN,
        "set_settings",
        {
            "entry_id": entry.entry_id,
            "device_key": device_key,
            "settings": {
                "grid_auto_start_charge_soc": 30,
                "grid_auto_exit_charge_soc": 80,
            },
        },
        blocking=True,
        return_response=True,
    )
    assert response == {
        "changed": [],
        "skipped": ["grid_auto_exit_charge_soc", "grid_auto_start_charge_soc"],
    }
    assert len(unit_writes) == 3

    # Start SOC >= stop SOC is rejected before any register write.
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            DOMAIN,
            "set_settings",
            {
                "entry_id": entry.entry_id,
                "device_key": device_key,
                "settings": {"grid_auto_start_charge_soc": 90},
            },
            blocking=True,
            return_response=True,
        )
    assert modbus_unit.holding[0x2120] == 30
    assert len(unit_writes) == 3


@pytest.mark.asyncio
async def test_tcp_controls_throttle_after_two_writes(hass, modbus_unit) -> None:
    entry = await _setup_tcp_entry(hass, modbus_unit)
    start_id = _entity_id(hass, entry, "number", "number_grid_auto_start_charge_soc")
    exit_id = _entity_id(hass, entry, "number", "number_grid_auto_exit_charge_soc")
    unit_writes = []
    modbus_unit.on_write(unit_writes.append)

    for entity_id, value in ((start_id, 30), (exit_id, 80)):
        await hass.services.async_call(
            "number",
            "set_value",
            {"entity_id": entity_id, "value": value},
            blocking=True,
        )
    assert len(unit_writes) == 2

    with pytest.raises(HomeAssistantError, match="At most 2 writes per"):
        await hass.services.async_call(
            "number",
            "set_value",
            {
                "entity_id": _entity_id(
                    hass, entry, "number", "number_battery_max_charged_current"
                ),
                "value": 150.0,
            },
            blocking=True,
        )
    assert len(unit_writes) == 2


@pytest.mark.asyncio
async def test_tcp_controls_read_back_failure_keeps_reported_value(
    hass, modbus_unit
) -> None:
    entry = await _setup_tcp_entry(hass, modbus_unit)
    start_id = _entity_id(hass, entry, "number", "number_grid_auto_start_charge_soc")

    # Simulate a write that never took effect on the inverter.
    def undo_write(event: object) -> None:
        if getattr(event, "address", None) == 0x2120:
            modbus_unit.holding[0x2120] = [20]

    ignore_write = modbus_unit.on_write(undo_write)
    await hass.services.async_call(
        "number", "set_value", {"entity_id": start_id, "value": 45}, blocking=True
    )
    await _fire_read_back(hass)
    assert float(hass.states.get(start_id).state) == 20.0
    ignore_write()


@pytest.mark.asyncio
async def test_tcp_unload_closes_pool(hass, modbus_unit, monkeypatch) -> None:
    entry = await _setup_tcp_entry(hass, modbus_unit)
    closed: list[bool] = []

    async def count_close(self) -> None:
        closed.append(True)

    monkeypatch.setattr(
        "custom_components.felicity_energy.modbus_tcp_link.TcpUnitPool.async_close",
        count_close,
    )
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert closed == [True]
