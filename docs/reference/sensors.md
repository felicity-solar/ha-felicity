# Sensors – Reference

## Power sensors

| Key | Name | Unit | Device Class | State Class |
|---|---|---|---|---|
| `solar_generation_power` | Solar generation power | `W` | `power` | `measurement` |
| `battery_power` | Battery charge/discharge power | `W` | `power` | `measurement` |
| `battery_soc` | Battery state of charge | `%` | `battery` | `measurement` |
| `grid_power` | Grid import/export power | `W` | `power` | `measurement` |
| `home_power` | House load | `W` | `power` | `measurement` |

**Sign convention:**
- Battery power: positive = charging, negative = discharging
- Grid power: positive = import (default), negative = export — reversible via options

**Cloud source:** `solar_generation_power`, `battery_power`, `grid_power` and
the house load come from `devicePowerData`. `grid_power` uses the
customer-confirmed `ctPower` replacement when `gridPower` is `0` or missing; the
resolved value also feeds the import/export channels behind the energy sensors.
`battery_soc` is `devicePowerData.emsSoc` (aliases `soc`, `batterySoc`, `battSoc`,
`btSOC`, `btSOC2`), reported as measured (see `api-endpoints.md`).

**TCP source (IVGM8K):** `grid_power` is the sum of `0x1173`/`0x1174`/`0x1175`,
the house load is the sum of `0x1120`/`0x1121`/`0x1122`, and `battery_soc` comes
from `0x1138` with `0x113B` as a fallback when the first battery is absent.
Missing registers stay `unknown` rather than becoming `0`.

## Energy sensors

| Key | Name | Unit | Device Class | State Class |
|---|---|---|---|---|
| `solar_energy` | Solar energy (today) | `kWh` | `energy` | `total` + `last_reset` |
| `grid_import_energy` | Grid import energy (today) | `kWh` | `energy` | `total` + `last_reset` |
| `grid_export_energy` | Grid export energy (today) | `kWh` | `energy` | `total` + `last_reset` |
| `battery_charge_energy` | Battery charge energy (today) | `kWh` | `energy` | `total` + `last_reset` |
| `battery_discharge_energy` | Battery discharge energy (today) | `kWh` | `energy` | `total` + `last_reset` |
| `home_energy` | Home consumption energy (today) | `kWh` | `energy` | `total` + `last_reset` |
| `solar_month_energy` | Solar energy (month) | `kWh` | `energy` | `total` + `last_reset` |
| `grid_import_month_energy` | Grid import energy (month) | `kWh` | `energy` | `total` + `last_reset` |
| `grid_export_month_energy` | Grid export energy (month) | `kWh` | `energy` | `total` + `last_reset` |
| `battery_charge_month_energy` | Battery charge energy (month) | `kWh` | `energy` | `total` + `last_reset` |
| `battery_discharge_month_energy` | Battery discharge energy (month) | `kWh` | `energy` | `total` + `last_reset` |
| `home_month_energy` | Home consumption energy (month) | `kWh` | `energy` | `total` + `last_reset` |

The energy sensors follow the **plant's** day record (`plantDataEnergy`, the
sum of all inverters) when the account has Open API access; a plant without
that record falls back to the selected inverter's own day record
(`deviceDataEnergy`), and without either they are integrated locally from the
power values. A 12-inverter plant reports 87.5 kWh of PV on the plant record
where the master alone has 46.1 kWh (verified 2026-12-14).

Local TCP (IVGM8K) reads native day and month registers directly, so both
cloud and TCP expose the same twelve counters with `last_reset` at local
midnight (day) and the first of the month at local midnight (month). Older
firmware that refuses the day/month registers still serves the lifetime
counters (`0x1195`–`0x11B0`); day and month deltas are derived from those with
persisted baselines. The cloud month counter sums the measured day totals of
the current month. This makes Home Assistant's daily/monthly `change`
statistics immune to missed 00:00 polls or multi-day outages. The automatic
dashboard's daily and monthly charts show the counter value at the end of each
day/month (the `state` statistic) and the live entity state for the current
day/month. On the
power-integration fallback (no native counters) all twelve entities switch to
`total_increasing` with no `last_reset`. See the Energy Dashboard guide.

## Plant sensors (sum of all inverters)

These five sensors belong to a separate device (`<plant> (plant)`) and are the
sum over every inverter of the plant - they are not shown on the inverter's
device page. Source: `devicePowerData` of each inverter, refreshed every five
minutes; a single failed inverter is skipped.

| Key | Name | Unit | Source |
|---|---|---|---|
| `plant_solar_power` | Plant solar power | `W` | sum of `pvPower` |
| `plant_grid_power` | Plant grid power | `W` | `gridPower` of the master (one site connection) |
| `plant_battery_power` | Plant battery power | `W` | sum of `emsPower` |
| `plant_home_power` | Plant home load | `W` | `meterPower` of the master (site meter) |
| `plant_battery_soc` | Plant battery state of charge | `%` | `emsSoc` of the master |

## Diagnostic sensors (Open API)

Read-only sensors fed by the Open API (`deviceDataBasic` / `deviceSetting`),
all with `entity_category: diagnostic`:

| Key | Name | Unit | Device Class | Source |
|---|---|---|---|---|
| `collector_sn` | Collector serial number | – | – | `deviceDataBasic.collectorSn`; Modbus TCP `0x5104`–`0x5113` (two ASCII digits per word, NUL padded) |
| `device_status` | Device status | – | – | `deviceDataBasic.status` (`FT` fault, `NM` normal, `AL` alarm, `OL` offline, `NR` inventory) |
| `work_mode` | Work mode | – | – | `deviceDataHistory.workMode` via `WORK_MODE_LABELS`; Modbus TCP `0x1100`; recorded as its own sensor so the device-info row has a real history |
| `device_model` | Device model | – | – | `deviceDataBasic.deviceModel` |
| `operated_mode` | Operating mode (setting) | – | `enum` | `deviceSetting.operatedMode`; Modbus TCP `0x2144` |
| `grid_auto_start_charge_soc` | Grid auto start charge SOC | `%` | – | `deviceSetting.gridAutoStartChargeSoc`; Modbus TCP `0x2120` |
| `grid_auto_exit_charge_soc` | Grid auto exit charge SOC | `%` | – | `deviceSetting.gridAutoExitChargeSoc`; Modbus TCP `0x2121` |
| `gen_auto_start_charge_soc` | Generator auto start charge SOC | `%` | – | `deviceSetting.genAutoStartChargeSoc`; Modbus TCP `0x2122` |
| `gen_auto_exit_charge_soc` | Generator auto exit charge SOC | `%` | – | `deviceSetting.genAutoExitChargeSoc`; Modbus TCP `0x2123` |
| `battery_max_charged_current` | Battery max charge current | `A` | `current` | `deviceSetting.batteryMaxChargedCurrent`; Modbus TCP `0x2117` (0.1 A) |
| `battery_max_discharge_current` | Battery max discharge current | `A` | `current` | `deviceSetting.batteryMaxDischargeCurrent`; Modbus TCP `0x2118` (0.1 A) |
| `heat_sink_temp` | Heat sink temperature | `°C` | `temperature` | `deviceDataHistory.tempMax`; Modbus TCP `max(0x1144, 0x1145)` (×1) |
| `ambient_temp` | Ambient temperature | `°C` | `temperature` | `deviceDataHistory.tempMin`; Modbus TCP `0x1146` (×1) |
| `firmware_version` | Firmware version | – | – | `deviceDataBasic.firmwareVersion` |
| `rated_power` | Rated power | `kWp` | – | `deviceDataBasic.ratedPower` |

The two temperature sensors are the inverter's **heat sink** (`tempMax`) and
**ambient** (`tempMin`) readings, confirmed by the customer on 2026-11-19.
`devTempMax`/`devTempMin` are not part of the T-REX payload and are not read;
the mislabelled `inverter_temp_*`/`battery_temp_*` entities of the 0.13.x
draft are removed by config-entry migration 5.

A missing value is `unknown`, never `0`. Unknown `operatedMode` codes outside
the spec enum are shown verbatim and appended to the enum options, so a factual
unknown code cannot break the entity.

## Diagnostic attributes

All sensors carry the following extra attributes:

| Attribute | Description |
|---|---|
| `last_reported` | Cloud: report time of the newest `deviceDataHistory` record (`deviceDataTime`, device local time). Modbus TCP: time of the last successful register read when the profile has no device timestamp |
| `work_mode` | Inverter running mode from `deviceDataHistory.dataList.workMode` (`operated_mode` is only the configured strategy) |
| `last_fault` | Newest fault of `deviceDataWarn` as `"<code> · <name>"` (e.g. `45 · Inverter voltage fault`). Attributes: `fault_code`, `fault_name`, `fault_type` (`F`/`W`), `fault_time`, `fault_count`. The state changes per fault, so the recorder history and the logbook carry the code and its meaning — the `problem` binary sensor only flips between on/off. |
| `device_sn` | Serial number of the detected device |
| `source` | `demo`, `open_api` or `modbus` |

`work_mode` is also available as the dedicated sensor above, which is what the
device-info dashboard row opens for history. `last_reported`, `source` and
`device_sn` are display-only there: their rows have no tap action, so they can
no longer open the grid-power graph of a shared entity.

Additionally, the battery SOC sensor carries the raw `devicePowerData` spec
value next to its state, and the grid sensor mirrors the resolved
Open API value:

| Attribute | On sensor | Description |
|---|---|---|
| `open_grid_power_w` | `grid_power` | Resolved Open API grid value: `devicePowerData.gridPower`, with `ctPower` replacing a `0`/missing grid port value (customer answer 2026-11-11). It always carries the specification sign (`positive = import`), so it differs from the displayed state while the `positive = export` option is active |
| `open_battery_soc` | `battery_soc` | Raw `devicePowerData.emsSoc`, the same value the state uses |

## Fault and alarm sensors (text)

| Key | Name | State |
|---|---|---|
| `problem` | Problem | fault code or `-` |
| `alarm` | Alarm | alarm code or `-` |

Cloud: the fault code comes from `/openApi/data/deviceDataWarn/{deviceSn}` (`warringType: F`), the alarm code from `W` events. Both sensors stay `unknown` while the event endpoint cannot be read — an account without Open API access never looks fault-free.

Modbus TCP: faults are the lowest set bit across `0x1112`–`0x1117` (bit position + 1, two digits); alarms use `0x110B`–`0x1110` the same way. Fault and alarm are independent: both can be active and are shown on their own sensor; `-` means no matching code is active. `0x1111` is not mapped.

## Control entities (opt-in)

Created by default; only an explicit `enable_controls: false` removes them. They are
`config` entities and never show an assumed value — after a write the
coordinator re-reads the device 30 s later.

| Platform | Key | Name | Unit | Range (fallback) |
|---|---|---|---|---|
| `select` | `operated_mode` | Operating mode | – | 0/1/2/4 |
| `number` | `grid_auto_start_charge_soc` | Grid charging start SOC | `%` | 0–100 |
| `number` | `grid_auto_exit_charge_soc` | Grid charging stop SOC | `%` | 5–100 |
| `number` | `gen_auto_start_charge_soc` | Generator start SOC | `%` | 0–100 |
| `number` | `gen_auto_exit_charge_soc` | Generator stop SOC | `%` | 5–100 |
| `number` | `battery_max_charged_current` | Maximum charge current | `A` | 0–55 |
| `number` | `battery_max_discharge_current` | Maximum discharge current | `A` | 0–55 |

The ranges are fallbacks; `deviceSetting/params` wins when it answers. Before
every write the current setting is read: an already matching value is skipped
and consumes no write slot. Only masters and stand-alone devices accept
writes, at most twice per minute. The `select` labels come from the device's
`deviceSetting/params`; the confirmed family profile is the fallback. Without
either, no select is created and the repair issue `unknown_device_family`
appears (`DESIGN.md` §7.5).
