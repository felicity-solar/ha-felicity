"""Tests for the Open API parsers and client methods.

The hand-written fixtures encode the mapping specification (2026-11-10,
``docs/OPEN_API_CONTRACT.md`` §1.3). The ``REAL_*_BODY`` fixtures are the
anonymised real response bodies the customer delivered on 2026-11-11 —
serial and plant id replaced, the Chinese ``alias`` omitted.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

import pytest

from custom_components.felicity_energy.api_cloud import (
    FelicityApiClient,
    FelicityApiError,
    FelicityClientConfig,
)
from custom_components.felicity_energy.const import AUTH_MODE_LOGIN
from custom_components.felicity_energy.open_api import (
    DEVICE_STATUS_ALARM,
    DEVICE_STATUS_FAULT,
    DEVICE_STATUS_INVENTORY,
    DEVICE_STATUS_NORMAL,
    DEVICE_STATUS_OFFLINE,
    OPERATED_MODE_LABELS,
    PLANT_STATUS_ERROR,
    PLANT_STATUS_OFFLINE,
    PLANT_STATUS_ONLINE,
    PLANT_STATUS_UNKNOWN,
    DevicePower,
    DeviceRole,
    history_page_count,
    history_records,
    parse_device_basic,
    parse_device_energy,
    parse_device_history,
    parse_device_power,
    parse_device_setting,
    parse_device_warns,
    parse_devices,
    parse_plant_day_energy,
    parse_plant_energy,
    parse_plant_power,
    parse_plants,
    parse_setting_params,
    resolve_grid_power,
)

PLANTS_PAYLOAD = {
    "code": 200,
    "message": "success",
    "data": {
        "list": [
            {
                "plantId": "P1",
                "plantName": "My Home (50K)",
                "status": "NM",
                "capacity": "50",
                "ownerName": "Example Owner",
                "installationDate": "2024-08-20",
            },
            {
                "plantId": "P2",
                "plantName": "Second Plant",
                "status": "OL",
                "capacityKwp": 29.9,
            },
            {"plantName": "broken entry without id"},
        ]
    },
}

PLANT_POWER_PAYLOAD = {
    "code": 200,
    "data": {
        "plantId": "P1",
        "pvPower": 4321.5,
        "gridPower": -120.0,
        "batteryPower": 800.0,
        "batterySoc": 72,
        "loadPower": 3390.0,
        "dataTimeStr": "2026-11-02 14:31:00",
    },
}

PLANT_ENERGY_PAYLOAD = {
    "code": 200,
    "data": {
        "plantId": "P1",
        "pvEnergyToday": "51.7",
        "pvEnergyMonth": 139.4,
        "pvEnergyYear": None,
        "pvEnergyTotal": 8219.7,
        "gridImportToday": 1.9,
        "gridExportToday": 2.8,
        "batteryChargeToday": 4.5,
        "batteryDischargeToday": 0.5,
    },
}

DEVICES_PAYLOAD = {
    "code": 200,
    "data": {
        "devices": [
            {
                "deviceSn": "SN-TEST-0001",
                "plantId": "P1",
                "deviceModel": "IVGM6KLP1G2",
                "typeCode": "112",
                "subTypeCode": "12150",
                "moduleVersion": "1.2.3",
                "online": True,
                "ratedPower": 6,
            },
            {"deviceModel": "no serial"},
        ]
    },
}

# Field names and ranges per the Data Point & Cloud API Mapping Specification
# (Phase 1 Baseline, 2026-11-10).
DEVICE_POWER_PAYLOAD = {
    "code": 200,
    "message": "success",
    "data": {
        "deviceSn": "SN-TEST-0001",
        "pvPower": 4820.5,
        "emsSoc": 76,
        "emsPower": -1250.0,
        "gridPower": 315.0,
        "meterPower": 2980.0,
    },
}

# Field names, enum and ranges per the Data Point & Cloud API Mapping
# Specification (Phase 1 Baseline, 2026-11-10).
DEVICE_SETTING_PAYLOAD = {
    "code": 200,
    "message": "success",
    "data": {
        "deviceSn": "SN-TEST-0001",
        "operatedMode": 1,
        "gridAutoStartChargeSoc": 25,
        "gridAutoExitChargeSoc": 75,
        "genAutoStartChargeSoc": 25,
        "genAutoExitChargeSoc": 75,
        "batteryMaxChargedCurrent": 50,
        "batteryMaxDischargeCurrent": 40,
    },
}

# Anonymised real bodies of 2026-11-11 (customer answers). Serial and plant id
# replaced, Chinese alias omitted. They pin the payload shape: numbers as
# strings in watts, "no data" as null, a flat deviceSetting object.
REAL_DEVICE_POWER_BODY = {
    "code": 200,
    "message": "Success",
    "data": {
        "plantId": "P1",
        "plantName": None,
        "meterPower": "0",
        "pvPower": "5209",
        "smartLoadPower": None,
        "genPower": "0",
        "gridPower": "13340",
        "emsPower": "16051",
        "microInvPower": None,
        "ctPower": "-13400",
        "backupLoadPower": "1610",
        "inverterPower": "-11760",
        "emsSoc": None,
        "deviceSn": "SN-TEST-0001",
    },
}

REAL_DEVICE_BASIC_BODY = {
    "code": 200,
    "message": "Success",
    "data": {
        "deviceSn": "SN-TEST-0001",
        "deviceType": "INV",
        "deviceModel": "IVGM16KLP2G1-US",
        "status": "NM",
        "ratedPower": "16",
        "collectorSn": "COL-TEST-0001",
        "moduleVersion": "2.17",
        "displayVersion": "126",
        "controlVersion": "1650",
        "controlVersion2": "1628",
        "firmwareVersion": None,
        "iapVersion": "1628",
        "type": "337",
        "subType": "1093",
    },
}

REAL_DEVICE_SETTING_BODY = {
    "code": 200,
    "message": "Success",
    "data": {
        "operatedMode": 1,
        "gridAutoStartChargeSoc": 25,
        "gridAutoExitChargeSoc": 75,
        "genAutoStartChargeSoc": 25,
        "genAutoExitChargeSoc": 75,
        "batteryMaxChargedCurrent": 50,
        "batteryMaxDischargeCurrent": 40,
    },
}


class FakeResponse:
    """Minimal aiohttp response double."""

    def __init__(
        self,
        payload: Any = None,
        *,
        status: int = 200,
        text: str | None = None,
    ) -> None:
        self.status = status
        self.headers = {"Content-Type": "application/json"}
        self._text = text if text is not None else json.dumps(payload)

    async def text(self) -> str:
        return self._text

    async def __aenter__(self) -> FakeResponse:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None


class FakeSession:
    """Queue based aiohttp ClientSession double."""

    def __init__(self, responses: list[FakeResponse]) -> None:
        self.responses = list(responses)
        self.requests: list[dict[str, Any]] = []

    def request(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        self.requests.append({"method": method, "url": url, **kwargs})
        return self.responses.pop(0)


# -- parsers ---------------------------------------------------------------


def test_parse_plants_maps_the_portal_columns() -> None:
    plants = parse_plants(PLANTS_PAYLOAD)

    assert [plant.plant_id for plant in plants] == ["P1", "P2"]
    first = plants[0]
    assert first.name == "My Home (50K)"
    assert first.status == PLANT_STATUS_ONLINE
    assert first.capacity_kwp == 50.0
    assert first.owner == "Example Owner"
    assert first.installed_on == datetime(2024, 8, 20)
    assert plants[1].status == PLANT_STATUS_OFFLINE
    assert plants[1].capacity_kwp == 29.9


def test_parse_plants_skips_entries_without_id() -> None:
    assert len(parse_plants(PLANTS_PAYLOAD)) == 2


def test_parse_plants_maps_the_confirmed_short_codes() -> None:
    """NM/OL/AL/FT map like the device endpoints; NR/inventory is unknown."""
    plants = parse_plants(
        {
            "data": [
                {"plantId": "PA", "status": "NM"},
                {"plantId": "PB", "status": "OL"},
                {"plantId": "PC", "status": "AL"},
                {"plantId": "PD", "status": "FT"},
                {"plantId": "PE", "status": "inventory"},
            ]
        }
    )

    assert [plant.status for plant in plants] == [
        PLANT_STATUS_ONLINE,
        PLANT_STATUS_OFFLINE,
        PLANT_STATUS_ERROR,
        PLANT_STATUS_ERROR,
        PLANT_STATUS_UNKNOWN,
    ]


def test_parse_plants_accepts_the_real_datalist_envelope() -> None:
    """The customer sample wraps the list in data.dataList (2026-11-11)."""
    plants = parse_plants(
        {
            "code": 200,
            "message": "Success",
            "data": {
                "dataList": [
                    {"plantId": "P1", "plantName": "Home", "plantAuthority": 1}
                ],
                "total": None,
                "pageSize": "1",
            },
        }
    )

    assert [plant.plant_id for plant in plants] == ["P1"]


def test_parse_devices_accepts_the_real_datalist_envelope() -> None:
    """devices/list uses the same envelope; OL is offline (2026-11-11)."""
    devices = parse_devices(
        {
            "data": {
                "dataList": [
                    {
                        "deviceSn": "SN-TEST-0001",
                        "deviceType": "OTHER",
                        "deviceRole": 0,
                        "status": "OL",
                    }
                ]
            }
        }
    )

    assert len(devices) == 1
    assert devices[0].status == DEVICE_STATUS_OFFLINE
    assert devices[0].online is False


def test_parse_plant_power_reads_the_ems_soc() -> None:
    """The plant-level body reports the SOC as emsSoc (sample 2026-11-11)."""
    power = parse_plant_power(
        {
            "code": 200,
            "data": {
                "plantId": "P1",
                "pvPower": "1071",
                "gridPower": "-3706",
                "emsPower": "-2819",
                "emsSoc": "49.5",
            },
        }
    )

    assert power.battery_soc == 49.5
    assert power.pv_power_w == 1071.0


def test_plant_power_reports_a_measured_zero_soc() -> None:
    """Since the legacy payload is gone, ``emsSoc: 0`` is a real 0 %."""
    power = parse_plant_power(
        {"data": {"plantId": "P1", "emsSoc": "0", "battSoc": "72"}}
    )

    assert power.battery_soc == 0.0


def test_parse_plants_maps_error_status() -> None:
    plants = parse_plants({"data": [{"plantId": "P3", "status": "fault"}]})

    assert plants[0].status == PLANT_STATUS_ERROR


def test_parse_plant_day_energy_maps_the_real_record() -> None:
    """Real plantDataEnergy record of 2026-12-14 (12-inverter canteen plant)."""
    payload = {
        "code": 200,
        "data": {
            "records": [
                {
                    "plantName": "50Kw*12 canteen",
                    "dataTime": "2026-12-14",
                    "gridInput": "279",
                    "feedOutput": "0.1",
                    "generateEnergy": "87.5",
                    "batCharEnergy": "281.1",
                    "bat2ChartEnergy": "176.1",
                    "batDisEnergy": "305.8",
                    "batDis2Energy": "185.9",
                    "gridTiedEnergy": "347.1",
                }
            ],
            "total": 1,
        },
    }

    energy = parse_plant_day_energy(payload)

    assert energy is not None
    assert energy.day == "2026-12-14"
    assert energy.solar_kwh == 87.5
    assert energy.grid_import_kwh == 279.0
    assert energy.grid_export_kwh == 0.1
    # Both battery banks count towards the plant totals.
    assert energy.battery_charge_kwh == 457.2
    assert energy.battery_discharge_kwh == 491.7
    assert energy.home_kwh == 347.1


def test_parse_plant_day_energy_without_record_is_none() -> None:
    empty = {"code": 200, "data": {"records": [], "total": 0}}

    assert parse_plant_day_energy(empty) is None


def test_parse_plant_power_keeps_missing_values_empty() -> None:
    power = parse_plant_power(PLANT_POWER_PAYLOAD)

    assert power.plant_id == "P1"
    assert power.pv_power_w == 4321.5
    assert power.grid_power_w == -120.0
    assert power.battery_power_w == 800.0
    assert power.battery_soc == 72.0
    assert power.load_power_w == 3390.0
    assert power.last_reported == datetime(2026, 11, 2, 14, 31)


def test_parse_plant_power_does_not_invent_zero() -> None:
    power = parse_plant_power({"data": {"plantId": "P1"}})

    assert power.pv_power_w is None
    assert power.battery_soc is None


def test_parse_plant_energy_reads_strings_and_keeps_none() -> None:
    energy = parse_plant_energy(PLANT_ENERGY_PAYLOAD, "P1")

    assert energy.solar_today_kwh == 51.7
    assert energy.solar_month_kwh == 139.4
    assert energy.solar_year_kwh is None  # null stays null, never 0
    assert energy.solar_total_kwh == 8219.7
    assert energy.battery_charge_today_kwh == 4.5


def test_parse_devices_skips_entries_without_serial() -> None:
    devices = parse_devices(DEVICES_PAYLOAD)

    assert len(devices) == 1
    device = devices[0]
    assert device.device_sn == "SN-TEST-0001"
    assert device.plant_id == "P1"
    assert device.model == "IVGM6KLP1G2"
    assert device.type_code == "112"
    assert device.sub_type_code == "12150"
    assert device.firmware_version == "1.2.3"
    assert device.online is True
    assert device.rated_power_kwp == 6.0


def test_parse_device_basic_accepts_a_single_object() -> None:
    device = parse_device_basic({"code": 200, "data": {"deviceSn": "SN1"}})

    assert device is not None
    assert device.device_sn == "SN1"
    assert device.model is None


def test_parse_device_basic_reads_collector_and_status() -> None:
    device = parse_device_basic(
        {
            "code": 200,
            "data": {
                "deviceSn": "SN1",
                "collectorSn": "COL-77",
                "status": "alarm",
                "type": "IV",
                "subType": "12150",
            },
        }
    )

    assert device is not None
    assert device.collector_sn == "COL-77"
    assert device.status == DEVICE_STATUS_ALARM
    # An alarming device is still connected.
    assert device.online is True
    assert device.device_type == "IV"
    assert device.type_code is None
    assert device.sub_type_code == "12150"


def test_parse_device_basic_maps_the_status_enum_and_online() -> None:
    """The spec enumerates normal | alarm | offline | inventory.

    Only the connection-bearing states derive ``online``; "inventory" and
    unknown words stay None instead of inventing a connection. The short codes
    are customer-confirmed on 2026-11-11: FT = Fault, NM = Normal, AL = Alarm,
    OL = Offline, NR = Inventory — OL must not be read as "online".
    """
    cases = {
        "normal": (DEVICE_STATUS_NORMAL, True),
        "alarm": (DEVICE_STATUS_ALARM, True),
        "offline": (DEVICE_STATUS_OFFLINE, False),
        "inventory": (DEVICE_STATUS_INVENTORY, None),
        "1": (DEVICE_STATUS_NORMAL, True),
        "0": (DEVICE_STATUS_OFFLINE, False),
        "on": (DEVICE_STATUS_NORMAL, True),
        "no": (DEVICE_STATUS_OFFLINE, False),
        # Real body of 2026-11-11 plus the customer code list.
        "NM": (DEVICE_STATUS_NORMAL, True),
        "AL": (DEVICE_STATUS_ALARM, True),
        "OL": (DEVICE_STATUS_OFFLINE, False),
        "NR": (DEVICE_STATUS_INVENTORY, None),
        "FT": (DEVICE_STATUS_FAULT, True),
        "maintenance": ("maintenance", None),
    }
    for raw, (expected_status, expected_online) in cases.items():
        device = parse_device_basic({"deviceSn": "SN1", "status": raw})
        assert device is not None
        assert device.status == expected_status, raw
        assert device.online is expected_online, raw


def test_parse_device_basic_explicit_online_wins_over_status() -> None:
    """An explicit ``online`` field is authoritative over the status word."""
    conflicting = parse_device_basic(
        {"deviceSn": "SN1", "status": "normal", "online": False}
    )
    assert conflicting is not None
    assert conflicting.status == DEVICE_STATUS_NORMAL
    assert conflicting.online is False

    opposite = parse_device_basic(
        {"deviceSn": "SN1", "status": "offline", "online": True}
    )
    assert opposite is not None
    assert opposite.online is True

    without_status = parse_device_basic({"deviceSn": "SN1", "online": False})
    assert without_status is not None
    assert without_status.status is None
    assert without_status.online is False


def test_parse_device_power_maps_the_spec_fields() -> None:
    power = parse_device_power(DEVICE_POWER_PAYLOAD)

    assert power.device_sn == "SN-TEST-0001"
    assert power.pv_power_w == 4820.5
    assert power.battery_soc == 76.0
    assert power.battery_power_w == -1250.0
    assert power.grid_power_w == 315.0
    assert power.load_power_w == 2980.0


def test_parse_power_accepts_bt_soc_service_fields() -> None:
    device = parse_device_power({"data": {"btSOC": "55.5"}})
    plant = parse_plant_power({"data": {"btSOC": "", "btSOC2": "66.6"}})

    assert device.battery_soc == 55.5
    assert plant.battery_soc == 66.6


def test_parse_device_power_keeps_missing_values_empty() -> None:
    """A missing measurement stays None — never an invented 0."""
    power = parse_device_power({"code": 200, "data": {"deviceSn": "SN1"}})

    assert power.device_sn == "SN1"
    assert power.pv_power_w is None
    assert power.battery_soc is None
    assert power.battery_power_w is None
    assert power.grid_power_w is None
    assert power.load_power_w is None


def test_real_device_power_body_of_2026_11_11() -> None:
    """The customer's real body: numeric strings in watts, null = no data."""
    power = parse_device_power(REAL_DEVICE_POWER_BODY)

    assert power.device_sn == "SN-TEST-0001"
    assert power.pv_power_w == 5209.0  # "5209" — strings parse fine
    assert power.battery_power_w == 16051.0
    assert power.grid_power_w == 13340.0  # grid port, + import
    assert power.ct_power_w == -13400.0  # CT reading, opposite sign here
    assert power.load_power_w == 0.0  # reported zero is kept, not hidden
    assert power.battery_soc is None  # "emsSoc": null stays None, never 0
    # The fields that feed no entity stay available for diagnosis.
    assert power.raw["backupLoadPower"] == "1610"
    assert power.raw["inverterPower"] == "-11760"
    assert power.raw["plantId"] == "P1"
    assert power.raw["smartLoadPower"] is None


def test_parse_device_power_finds_a_nested_gateway_wrapper() -> None:
    """An extra wrapper around the record must not turn valid values into empty."""
    power = parse_device_power(
        {
            "code": 200,
            "data": {
                "powerData": {
                    "deviceSn": "SN1",
                    "pvPower": "1200",
                    "meterPower": "400",
                }
            },
        }
    )

    assert power.device_sn == "SN1"
    assert power.pv_power_w == 1200.0
    assert power.load_power_w == 400.0


def test_resolve_grid_power_applies_the_ct_replacement() -> None:
    """Customer answer of 2026-11-11: a 0/missing gridPower yields to ctPower.

    Both fields use + import / - export; a real 0 and a missing pair must not
    turn into an invented reading.
    """
    cases = [
        (DevicePower(grid_power_w=0.0, ct_power_w=3600.0), 3600.0),
        (DevicePower(grid_power_w=0.0, ct_power_w=-3600.0), -3600.0),
        (DevicePower(grid_power_w=None, ct_power_w=2500.0), 2500.0),
        # The CT reading only replaces a zero/missing grid port value.
        (DevicePower(grid_power_w=13340.0, ct_power_w=-13400.0), 13340.0),
        (DevicePower(grid_power_w=0.0, ct_power_w=None), 0.0),
        (DevicePower(grid_power_w=0.0, ct_power_w=0.0), 0.0),
        (DevicePower(), None),
    ]
    for power, expected in cases:
        assert resolve_grid_power(power) == expected


def test_real_device_basic_body_of_2026_11_11() -> None:
    """The customer's real body: status "NM" and ratedPower in kWp."""
    device = parse_device_basic(REAL_DEVICE_BASIC_BODY)

    assert device is not None
    assert device.device_sn == "SN-TEST-0001"
    assert device.status == DEVICE_STATUS_NORMAL  # "NM" = Normal (confirmed)
    assert device.online is True
    assert device.model == "IVGM16KLP2G1-US"
    assert device.device_type == "INV"
    assert device.type_code is None
    assert device.collector_sn == "COL-TEST-0001"
    # The version chain prefers moduleVersion; firmwareVersion is null here.
    assert device.firmware_version == "2.17"
    # Customer-confirmed on 2026-11-11: "16" is 16 kWp, not 16000 W.
    assert device.rated_power_kwp == 16.0


def test_real_device_setting_body_of_2026_11_11() -> None:
    """The customer's real read body is a flat object with numeric values."""
    setting = parse_device_setting(REAL_DEVICE_SETTING_BODY, "SN-TEST-0001")

    assert setting.device_sn == "SN-TEST-0001"  # not in the body: path serial
    assert setting.operated_mode == 1  # numeric, not "1"
    assert setting.grid_auto_start_charge_soc == 25.0
    assert setting.grid_auto_exit_charge_soc == 75.0
    assert setting.gen_auto_start_charge_soc == 25.0
    assert setting.gen_auto_exit_charge_soc == 75.0
    assert setting.battery_max_charged_current == 50.0
    assert setting.battery_max_discharge_current == 40.0
    assert "content" not in setting.raw  # flat, no content envelope


def test_parse_device_power_keeps_a_reported_zero() -> None:
    """A measured 0 is a value, not a gap — only missing data becomes None."""
    power = parse_device_power(
        {
            "data": {
                "pvPower": 0,
                "meterPower": 0,
                "emsSoc": 0,
                "gridPower": 0,
                "emsPower": 0,
            }
        }
    )

    assert power.pv_power_w == 0.0
    assert power.load_power_w == 0.0
    assert power.battery_soc == 0.0
    assert power.grid_power_w == 0.0
    assert power.battery_power_w == 0.0


def test_parse_device_power_keeps_the_path_serial_when_the_body_omits_it() -> None:
    power = parse_device_power({"data": {"pvPower": 100}}, "SN-TEST-0001")

    assert power.device_sn == "SN-TEST-0001"
    assert power.pv_power_w == 100.0


def test_parse_device_setting_maps_the_spec_fields() -> None:
    setting = parse_device_setting(DEVICE_SETTING_PAYLOAD)

    assert setting.device_sn == "SN-TEST-0001"
    assert setting.operated_mode == 1
    assert setting.grid_auto_start_charge_soc == 25.0
    assert setting.grid_auto_exit_charge_soc == 75.0
    assert setting.gen_auto_start_charge_soc == 25.0
    assert setting.gen_auto_exit_charge_soc == 75.0
    assert setting.battery_max_charged_current == 50.0
    assert setting.battery_max_discharge_current == 40.0


def test_parse_device_setting_keeps_missing_values_empty() -> None:
    """A value the cloud does not report stays None — never an invented 0."""
    setting = parse_device_setting({"code": 200, "data": {"deviceSn": "SN1"}})

    assert setting.device_sn == "SN1"
    assert setting.operated_mode is None
    assert setting.grid_auto_start_charge_soc is None
    assert setting.grid_auto_exit_charge_soc is None
    assert setting.gen_auto_start_charge_soc is None
    assert setting.gen_auto_exit_charge_soc is None
    assert setting.battery_max_charged_current is None
    assert setting.battery_max_discharge_current is None


def test_parse_device_setting_reads_modes_and_rejects_non_integers() -> None:
    """Mode codes arrive as numbers or strings; "auto" must not become a mode."""
    from_string = parse_device_setting({"data": {"operatedMode": "4"}})
    assert from_string.operated_mode == 4

    out_of_enum = parse_device_setting({"data": {"operatedMode": 3}})
    assert out_of_enum.operated_mode == 3  # kept, not dropped — display only

    invalid = parse_device_setting({"data": {"operatedMode": "auto"}})
    assert invalid.operated_mode is None

    fractional = parse_device_setting({"data": {"operatedMode": 1.5}})
    assert fractional.operated_mode is None  # never rounded into another mode


def test_parse_device_setting_keeps_a_reported_zero() -> None:
    """Mode 0 and a measured 0 % are values, not gaps."""
    zero = parse_device_setting(
        {"data": {"operatedMode": 0, "gridAutoStartChargeSoc": 0}}
    )

    assert zero.operated_mode == 0
    assert zero.grid_auto_start_charge_soc == 0.0


def test_parse_device_setting_rejects_bools_and_huge_integers() -> None:
    """A bool is not a mode/current; an absurd integer must not crash a poll."""
    flag = parse_device_setting(
        {"data": {"batteryMaxChargedCurrent": True, "operatedMode": False}}
    )
    assert flag.battery_max_charged_current is None
    assert flag.operated_mode is None

    huge = parse_device_setting({"data": {"operatedMode": 10**400}})
    assert huge.operated_mode is None


def test_parse_device_setting_unwraps_a_content_envelope() -> None:
    """The write body uses ``content``; sibling fields outside it survive."""
    setting = parse_device_setting(
        {
            "code": 200,
            "data": {
                "deviceSn": "OUTER-SN",
                "operatedMode": 2,
                "content": {"gridAutoStartChargeSoc": 25},
            },
        }
    )

    assert setting.device_sn == "OUTER-SN"
    assert setting.operated_mode == 2
    assert setting.grid_auto_start_charge_soc == 25.0


def test_parse_device_setting_falls_back_to_the_path_serial() -> None:
    """The production call passes the serial from the URL."""
    setting = parse_device_setting({"data": {"operatedMode": 1}}, "PATH-SN")

    assert setting.device_sn == "PATH-SN"
    assert setting.operated_mode == 1


def test_non_finite_numbers_are_rejected() -> None:
    """inf must never surface as a SOC or energy reading."""
    from_string = parse_plant_energy(
        {"data": {"plantId": "P1", "pvEnergyToday": "9" * 400}}
    )
    assert from_string.solar_today_kwh is None

    from_json = parse_plant_energy(
        {"data": {"plantId": "P1", "pvEnergyToday": float("inf")}}
    )
    assert from_json.solar_today_kwh is None


def test_operated_mode_labels_cover_the_spec_enum() -> None:
    """0/1/2/4 are labelled, 3 does not exist in the spec."""
    assert set(OPERATED_MODE_LABELS) == {0, 1, 2, 4}
    assert OPERATED_MODE_LABELS[0] == "Selling First"


# -- client ----------------------------------------------------------------


def _client(session: FakeSession) -> FelicityApiClient:
    return FelicityApiClient(
        session,
        FelicityClientConfig(auth_mode=AUTH_MODE_LOGIN, access_token="token"),
    )


@pytest.mark.asyncio
async def test_client_get_plants_uses_the_open_api_path() -> None:
    session = FakeSession([FakeResponse(PLANTS_PAYLOAD)])
    plants = await _client(session).async_get_plants()

    assert len(plants) == 2
    assert session.requests[0]["url"].endswith("/openApi/plants/list")


@pytest.mark.asyncio
async def test_client_get_plant_power_builds_the_path() -> None:
    session = FakeSession([FakeResponse(PLANT_POWER_PAYLOAD)])
    power = await _client(session).async_get_plant_power("P1")

    assert power.pv_power_w == 4321.5
    assert session.requests[0]["url"].endswith("/openApi/data/plantPowerData/P1")


@pytest.mark.asyncio
async def test_client_get_plant_energy_passes_period() -> None:
    session = FakeSession([FakeResponse(PLANT_ENERGY_PAYLOAD)])
    energy = await _client(session).async_get_plant_energy("P1", period="month")

    assert energy.solar_month_kwh == 139.4
    assert session.requests[0]["params"] == {"plantId": "P1", "type": "month"}


@pytest.mark.asyncio
async def test_client_get_plant_devices_passes_plant_id() -> None:
    session = FakeSession([FakeResponse(DEVICES_PAYLOAD)])
    devices = await _client(session).async_get_plant_devices("P1")

    assert devices[0].device_sn == "SN-TEST-0001"
    assert session.requests[0]["params"] == {
        "plantId": "P1",
        "pageNum": "1",
        "pageSize": "100",
    }


def test_parse_plant_energy_reads_a_nested_list() -> None:
    """``data.list`` must be unwrapped before picking the record."""
    energy = parse_plant_energy(
        {"code": 200, "data": {"list": [{"plantId": "P1", "pvEnergyToday": 51.7}]}}
    )

    assert energy.plant_id == "P1"
    assert energy.solar_today_kwh == 51.7


def test_parse_plant_power_accepts_quoted_identifiers() -> None:
    power = parse_plant_power({"data": {"plantId": " P-1 ", "pvPower": "1234.5"}})

    assert power.plant_id == "P-1"
    assert power.pv_power_w == 1234.5


def test_unit_suffixed_values_are_rejected() -> None:
    """Units are unconfirmed, so "3.2 kW" must not silently become 3.2 W."""
    energy = parse_plant_energy({"data": {"plantId": "P1", "pvEnergyToday": "3.2 kW"}})

    assert energy.solar_today_kwh is None


@pytest.mark.asyncio
async def test_client_sends_the_bearer_prefix_it_receives() -> None:
    """The login returns "Bearer_<jwt>"; the call must not double the prefix."""
    session = FakeSession([FakeResponse(PLANTS_PAYLOAD)])
    client = FelicityApiClient(
        session,
        FelicityClientConfig(auth_mode=AUTH_MODE_LOGIN, access_token="Bearer_abc"),
    )

    await client.async_get_plants()

    assert session.requests[0]["headers"]["Authorization"] == "Bearer_abc"
    # All /openApi/** calls use the node's open-api host (customer 2026-12-24).
    assert session.requests[0]["url"].startswith("https://open-api.felicitysolar.com/")


@pytest.mark.asyncio
async def test_client_get_device_basic_builds_the_path() -> None:
    payload = {"code": 200, "data": {"deviceSn": "SN-TEST-0001", "deviceModel": "X"}}
    session = FakeSession([FakeResponse(payload)])

    device = await _client(session).async_get_device_basic("SN-TEST-0001")

    assert device is not None
    assert device.model == "X"
    assert session.requests[0]["url"].endswith(
        "/openApi/data/deviceDataBasic/SN-TEST-0001"
    )


@pytest.mark.asyncio
async def test_client_get_device_power_builds_the_path() -> None:
    session = FakeSession([FakeResponse(DEVICE_POWER_PAYLOAD)])

    power = await _client(session).async_get_device_power("SN-TEST-0001")

    assert power.pv_power_w == 4820.5
    assert session.requests[0]["url"].endswith(
        "/openApi/data/devicePowerData/SN-TEST-0001"
    )


@pytest.mark.asyncio
async def test_client_get_device_setting_builds_the_path() -> None:
    session = FakeSession([FakeResponse(DEVICE_SETTING_PAYLOAD)])

    setting = await _client(session).async_get_device_setting("SN-TEST-0001")

    assert setting.operated_mode == 1
    assert session.requests[0]["method"] == "GET"
    assert session.requests[0]["url"].endswith(
        "/openApi/cmd/deviceSetting/SN-TEST-0001"
    )


@pytest.mark.asyncio
async def test_client_maps_400_and_non_json() -> None:
    session = FakeSession(
        [FakeResponse(None, status=400), FakeResponse({}, status=200)]
    )
    client = _client(session)

    with pytest.raises(FelicityApiError):
        await client.async_get_plants()

    session.responses = [FakeResponse(None, status=200, text="not json")]
    with pytest.raises(FelicityApiError):
        await client.async_get_plants()


@pytest.mark.asyncio
async def test_open_api_requests_send_the_language_header() -> None:
    """Vendor documentation: /openApi/** calls require Lang: en_US."""
    session = FakeSession([FakeResponse({"code": 200, "data": {"deviceSn": "SN1"}})])

    await _client(session).async_get_device_basic("SN1")

    assert session.requests[0]["headers"]["Lang"] == "en_US"
    # Some accounts only enable the Open API when this identifier is present.
    assert session.requests[0]["headers"]["X-User-Permission"] == "HomeAssistant"


def test_plant_power_reads_home_load_from_meter_power() -> None:
    """Customer answer 2026-11-12: meterPower is the home load at plant level."""
    power = parse_plant_power(
        {"meterPower": "2400", "gridPower": "0", "ctPower": "2400"}
    )

    assert power.load_power_w == 2400.0
    assert power.grid_power_w == 2400.0


def test_plant_power_does_not_use_meter_power_as_grid() -> None:
    power = parse_plant_power({"meterPower": "2400", "gridPower": "0"})

    assert power.grid_power_w == 0.0


# -- device warnings (deviceDataWarn, customer doc 2026-11-12) --------------

WARN_PAYLOAD = {
    "code": 200,
    "message": "Erfolg",
    "data": [
        {
            "deviceSn": "000000000000000001",
            "warringName": "PV2 Low voltage",
            "warringType": "W",
            "warnCode": "4",
            "dataTimeStr": "2024-06-20 09:08",
            "timeZone": "UTC+8",
        },
        {
            "deviceSn": "000000000000000001",
            "warringName": "Meter comm fail",
            "warringType": "F",
            "warnCode": "42",
            "dataTimeStr": "2024-06-19 09:41",
            "timeZone": "UTC+8",
        },
    ],
}


def test_parse_device_warns_maps_the_documented_fields() -> None:
    warns = parse_device_warns(WARN_PAYLOAD)

    assert [warn.name for warn in warns] == ["PV2 Low voltage", "Meter comm fail"]
    assert [warn.kind for warn in warns] == ["W", "F"]
    assert [warn.code for warn in warns] == ["4", "42"]
    assert warns[0].reported_at == datetime(2024, 6, 20, 9, 8)
    assert warns[0].time_zone == "UTC+8"
    assert warns[0].device_sn == "000000000000000001"


def test_parse_device_warns_keeps_a_missing_time_none() -> None:
    warns = parse_device_warns(
        {"code": 200, "data": [{"warringName": "Meter comm fail", "warnCode": 42}]}
    )

    assert warns[0].name == "Meter comm fail"
    assert warns[0].code == "42"
    assert warns[0].reported_at is None
    assert warns[0].kind is None


def test_parse_device_warns_empty_answer_is_a_real_empty_list() -> None:
    assert parse_device_warns({"code": 200, "data": []}) == []


def test_parse_device_warns_without_a_list_is_unknown() -> None:
    """An unexpected shape must not look like "no faults"."""
    assert parse_device_warns(None) is None
    assert parse_device_warns({"code": 200, "data": {"foo": "bar"}}) is None
    assert parse_device_warns({"code": 200}) is None


# -- device history / temperatures (customer doc 2026-11-12) ----------------

HISTORY_PAYLOAD = {
    "code": 200,
    "message": "Success",
    "data": {
        "dataList": [
            {
                "deviceSn": "SN1",
                "deviceDataTime": "2026-11-12 09:40:00",
                "devTempMax": "54.2",
                "devTempMin": "42.0",
                "tempMax": "28.3",
                "tempMin": "26.6",
            },
            {
                "deviceSn": "SN1",
                "deviceDataTime": "2026-11-12 09:35:00",
                "devTempMax": "53.9",
                "devTempMin": "41.7",
                "tempMax": "28.1",
                "tempMin": "26.4",
            },
        ]
    },
}


def test_parse_device_history_uses_the_newest_record() -> None:
    temps = parse_device_history(HISTORY_PAYLOAD)

    assert temps is not None
    # tempMax/tempMin are the inverter's heat sink and ambient readings; the
    # devTemp* fields are not part of the T-REX payload (2026-11-19).
    assert temps.heat_sink_c == 28.3
    assert temps.ambient_c == 26.6
    assert temps.last_reported == datetime(2026, 11, 12, 9, 40)
    assert temps.device_sn == "SN1"


def test_parse_device_history_keeps_missing_temperatures_none() -> None:
    temps = parse_device_history(
        {"code": 200, "data": {"dataList": [{"deviceDataTime": "2026-11-12 09:40:00"}]}}
    )

    assert temps is not None
    assert temps.heat_sink_c is None
    assert temps.ambient_c is None


def test_parse_device_history_without_a_list_is_unknown() -> None:
    assert parse_device_history(None) is None
    assert parse_device_history({"code": 200, "data": {}}) is None


def test_parse_device_history_without_timestamps_takes_the_first_record() -> None:
    temps = parse_device_history(
        {
            "code": 200,
            "data": {"dataList": [{"tempMax": "40.0"}, {"tempMax": "50.0"}]},
        }
    )

    assert temps is not None
    assert temps.heat_sink_c == 40.0
    assert temps.last_reported is None


def test_parse_utc_offset_reads_the_plant_zone() -> None:
    from datetime import timedelta, timezone

    from custom_components.felicity_energy.parsing import parse_utc_offset

    assert parse_utc_offset("UTC+08:00") == timezone(timedelta(hours=8))
    assert parse_utc_offset("UTC-05:00") == timezone(timedelta(hours=-5))
    assert parse_utc_offset("+05:30") == timezone(timedelta(hours=5, minutes=30))
    assert parse_utc_offset("Europe/Berlin") is None
    assert parse_utc_offset(None) is None


def test_parse_device_history_pins_the_record_to_the_plant_zone() -> None:
    from datetime import timedelta, timezone

    tz = timezone(timedelta(hours=8))
    temps = parse_device_history(HISTORY_PAYLOAD, tz=tz)

    assert temps is not None
    assert temps.last_reported == datetime(2026, 11, 12, 9, 40, tzinfo=tz)


DEVICE_ENERGY_PAYLOAD = {
    "code": 200,
    "data": {
        "records": [
            {
                "deviceSn": "000000000000000002",
                "dataTime": "2026-11-20",
                "gridInput": "3.2",
                "feedOutput": "3",
                "generateEnergy": "11.7",
                "batCharEnergy": "0.4",
                "bat2ChartEnergy": "0.2",
                "batDisEnergy": "25.8",
                "batDis2Energy": "13",
                "gridTiedEnergy": "270.1",
            }
        ]
    },
}


def test_combine_plant_powers_sums_the_inverters() -> None:
    from custom_components.felicity_energy.open_api import combine_plant_powers

    powers = [
        DevicePower(
            device_sn="MASTER",
            pv_power_w=1200.0,
            battery_power_w=-1400.0,
            grid_power_w=-100.0,
            load_power_w=17900.0,
            battery_soc=100.0,
        ),
        DevicePower(
            device_sn="SLAVE1",
            pv_power_w=900.0,
            battery_power_w=-200.0,
            grid_power_w=-1500.0,
            load_power_w=17900.0,
        ),
        DevicePower(device_sn="SLAVE2", pv_power_w=None),
    ]

    totals = combine_plant_powers(powers, master_sn="MASTER")

    assert totals.solar_power_w == pytest.approx(2100.0)
    assert totals.battery_power_w == pytest.approx(-1600.0)
    # Grid is the site connection: read from the master, not summed.
    assert totals.grid_power_w == pytest.approx(-100.0)
    # meterPower is the site meter: read once from the master, not summed.
    assert totals.home_power_w == pytest.approx(17900.0)
    assert totals.battery_soc == pytest.approx(100.0)


def test_combine_plant_powers_without_values_stays_unknown() -> None:
    from custom_components.felicity_energy.open_api import combine_plant_powers

    totals = combine_plant_powers([DevicePower(device_sn="SLAVE1")])

    assert totals.solar_power_w is None
    assert totals.grid_power_w is None
    assert totals.home_power_w is None


def test_parse_device_energy_uses_the_customer_mapping() -> None:
    energy = parse_device_energy(DEVICE_ENERGY_PAYLOAD)

    assert energy is not None
    assert energy.day == "2026-11-20"
    assert energy.solar_kwh == 11.7
    assert energy.grid_import_kwh == 3.2
    assert energy.grid_export_kwh == 3.0
    assert energy.battery_charge_kwh == pytest.approx(0.4)
    assert energy.battery_discharge_kwh == pytest.approx(25.8)
    assert energy.home_kwh == 270.1


def test_parse_device_energy_without_a_record_is_unknown() -> None:
    assert parse_device_energy({"code": 200, "data": {"records": []}}) is None


def test_history_page_count_reads_the_pagination() -> None:
    assert history_page_count({"data": {"totalPage": "5"}}) == 5
    assert history_page_count({"data": {"total": "601", "pageSize": "300"}}) == 3
    assert history_page_count({"data": {"dataList": []}}) == 1
    assert history_page_count(None) == 1


def test_history_records_returns_the_page() -> None:
    assert len(history_records(HISTORY_PAYLOAD)) == 2
    assert history_records(None) == []


DEVICES_LIST_SAMPLE = {
    "code": 200,
    "message": "Success",
    "data": {
        "dataList": [
            {
                "plantId": "PLANT-OFFICE",
                "plantName": "Office",
                "timeZone": "UTC+02:00",
                "deviceSn": "SN-OFFICE-0001",
                "alias": "Office",
                "deviceModel": "IVEM12048-II",
                "deviceType": "INV",
                "deviceRole": 0,
                "status": "NM",
                "typeCode": "80",
                "subTypeCode": "1046",
                "masterVersion": "4010",
                "slaveVersion": "102",
                "commVersion": "202",
                "hardwareVersion": "1002",
            }
        ]
    },
}


def test_parse_devices_reads_role_alias_and_versions() -> None:
    """Customer sample of 2026-11-12: devices/list carries the full record."""
    devices = parse_devices(DEVICES_LIST_SAMPLE)

    assert len(devices) == 1
    device = devices[0]
    assert device.device_sn == "SN-OFFICE-0001"
    assert device.role == 0
    assert device.alias == "Office"
    assert device.plant_name == "Office"
    assert device.model == "IVEM12048-II"
    assert device.status == DEVICE_STATUS_NORMAL
    assert device.online is True
    assert device.hardware_version == "1002"
    assert device.master_version == "4010"
    assert device.slave_version == "102"
    assert device.comm_version == "202"


def test_parse_devices_role_is_missing_for_old_bodies() -> None:
    devices = parse_devices(
        {"code": 200, "data": {"dataList": [{"deviceSn": "SN1", "plantId": "P1"}]}}
    )

    assert devices[0].role is None
    assert devices[0].hardware_version is None


def test_parse_devices_maps_the_role_to_the_enum() -> None:
    """deviceRole is a code, not a number: 0/1/2 have names."""
    devices = parse_devices(
        {
            "code": 200,
            "data": {
                "dataList": [
                    {"deviceSn": "SN-M", "deviceRole": 2},
                    {"deviceSn": "SN-S", "deviceRole": "1"},
                    {"deviceSn": "SN-A", "deviceRole": 0},
                    {"deviceSn": "SN-X", "deviceRole": 7},
                ]
            },
        }
    )

    assert devices[0].role is DeviceRole.MASTER
    assert devices[1].role is DeviceRole.SLAVE
    assert devices[2].role is DeviceRole.STANDALONE
    assert devices[3].role is None


# -- write path (customer rules 2026-11-13) ---------------------------------


def test_parse_setting_params_reads_the_documented_range() -> None:
    """``rang`` is "0~55"; fieldType and unit are irrelevant for the check."""
    params = parse_setting_params(
        {
            "code": 200,
            "data": [
                {
                    "field": "batteryMaxDischargeCurrent",
                    "rang": "0~55",
                    "fieldType": "number",
                    "unit": "A",
                },
                {"fieldName": "gridAutoStartChargeSoc", "rang": "10~90"},
            ],
        }
    )

    assert params.ranges["batteryMaxDischargeCurrent"].min_value == 0
    assert params.ranges["batteryMaxDischargeCurrent"].max_value == 55
    assert params.ranges["gridAutoStartChargeSoc"].max_value == 90


def test_parse_setting_params_accepts_a_field_keyed_object() -> None:
    """The body shape is unconfirmed; the dict spelling must work too."""
    params = parse_setting_params(
        {"code": 200, "data": {"batteryMaxDischargeCurrent": {"rang": "0~55"}}}
    )

    assert params.ranges["batteryMaxDischargeCurrent"].max_value == 55


def test_parse_setting_params_skips_unreadable_values() -> None:
    """A missing or malformed range never becomes a guessed limit."""
    params = parse_setting_params(
        {
            "data": [
                {"field": "a", "rang": "auto"},
                {"field": "", "rang": "0~1"},
                {"field": "b"},
            ]
        }
    )

    assert params.ranges == {}
    assert params.mode_labels == {}


@pytest.mark.asyncio
async def test_client_writes_the_documented_body() -> None:
    """Only the changed field goes into ``content``; POST has no serial path."""
    session = FakeSession([FakeResponse({"code": 200, "data": None})])
    client = _client(session)

    await client.async_write_device_setting(
        "SN-TEST-0001", {"gridAutoStartChargeSoc": 45}
    )

    request = session.requests[0]
    assert request["method"] == "POST"
    assert request["url"].endswith("/openApi/cmd/deviceSetting")
    assert request["json"] == {
        "deviceSn": "SN-TEST-0001",
        "content": {"gridAutoStartChargeSoc": 45},
    }


@pytest.mark.asyncio
async def test_client_resolves_the_device_role() -> None:
    """The guard needs the role of the configured serial."""
    session = FakeSession(
        [
            FakeResponse(
                {
                    "code": 200,
                    "data": {
                        "dataList": [
                            {"deviceSn": "SN-M", "deviceRole": 2},
                            {"deviceSn": "SN-S", "deviceRole": 1},
                        ]
                    },
                }
            )
        ]
    )
    client = _client(session)

    assert await client.async_get_device_role("P1", "sn-s") is DeviceRole.SLAVE
    assert session.requests[0]["url"].endswith("/openApi/devices/list")


@pytest.mark.asyncio
async def test_client_returns_no_role_for_an_unknown_serial() -> None:
    """Unknown must stay unknown so the writer refuses instead of guessing."""
    session = FakeSession([FakeResponse({"code": 200, "data": {"dataList": []}})])

    assert await _client(session).async_get_device_role("P1", "SN-X") is None


@pytest.mark.asyncio
async def test_client_requests_the_setting_params_with_the_type_codes() -> None:
    session = FakeSession(
        [
            FakeResponse(
                {
                    "code": 200,
                    "data": [{"field": "batteryMaxDischargeCurrent", "rang": "0~55"}],
                }
            )
        ]
    )

    params = await _client(session).async_get_device_setting_params("82", "12898")

    assert params.ranges["batteryMaxDischargeCurrent"].max_value == 55
    assert session.requests[0]["params"] == {
        "typeCode": "82",
        "subTypeCode": "12898",
    }


# Real shape from the vendor API export (`openApi.md`, update 2026-11-09):
# params answers a list of field records, not a dict.
REAL_SETTING_PARAMS_BODY = {
    "code": 200,
    "message": "Success",
    "data": [
        {
            "fieldName": "fpOverFrequencyDeratingEnd",
            "definition": "UF_transition frequency",
            "rang": "40~70",
            "unit": "HZ",
            "required": False,
            "fieldType": "Number",
            "description": "F(P) Over Frequency Derating End",
        },
        {
            "fieldName": "batteryMaxDischargeCurrent",
            "definition": "Max discharge current",
            "rang": "0~55",
            "unit": "A",
            "required": False,
            "fieldType": "Number",
            "description": "Battery max discharge current",
        },
        {
            "fieldName": "operatedMode",
            "definition": "Work Mode Setting",
            "rang": "0:Selling First 1:Zero Export To Grid Port "
            "2:Zero Export To CT 4:Selling First To CT",
            "unit": None,
            "required": False,
            "fieldType": "Number",
            "description": "Work mode",
        },
    ],
}


def test_real_setting_params_body_of_2026_11_09() -> None:
    """The vendor export pins the params body: fieldName + rang per record."""
    params = parse_setting_params(REAL_SETTING_PARAMS_BODY)

    assert params.ranges["batteryMaxDischargeCurrent"].min_value == 0
    assert params.ranges["batteryMaxDischargeCurrent"].max_value == 55
    assert params.ranges["fpOverFrequencyDeratingEnd"].min_value == 40
    assert params.ranges["fpOverFrequencyDeratingEnd"].max_value == 70
    # The device itself spells the enum labels; the live T-REX answer of
    # 2026-11-13 uses exactly the customer's mapping.
    assert params.mode_labels == {
        0: "Selling First",
        1: "Zero Export To Grid Port",
        2: "Zero Export To CT",
        4: "Selling First To CT",
    }


def test_devices_list_separates_family_word_and_numeric_type_code() -> None:
    """The live body carries both: deviceType INV and typeCode 82."""
    devices = parse_devices(
        {
            "code": 200,
            "data": {
                "dataList": [
                    {
                        "deviceSn": "SN1",
                        "deviceModel": "T-REX-50KHP3G01",
                        "deviceType": "INV",
                        "typeCode": "82",
                        "subTypeCode": "12898",
                        "deviceRole": 0,
                    }
                ]
            },
        }
    )

    assert devices[0].device_type == "INV"
    assert devices[0].type_code == "82"
    assert devices[0].sub_type_code == "12898"
