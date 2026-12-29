# Design: Felicity Energy v0.20.0

This document describes the complete architecture, the data flows, the
error strategy, the test strategy and the CI/CD topology of the integration.
It is written to serve both as a blueprint and as an operations manual.

- Repository: `https://github.com/felicity-solar/ha-felicity`
- Integration Domain: `felicity_energy`
- Version: `0.20.0`
- Target Home Assistant: `>= 2025.1` (developed and tested against 2026.12.1)
- IoT Class: `local_polling` (pragmatic compromise for the hybrid cloud/Modbus
  integration; cloud remains fully supported — see `docs/MODBUS_DESIGN.md`)

---

## 1. Goals and non-goals

### 1.1 Goals

1. Four reliable live sensors for PV, battery SOC, battery power and
   grid power.
2. Official HA patterns: `ConfigFlow`, `DataUpdateCoordinator`,
   `CoordinatorEntity`, `DeviceInfo`, `async_forward_entry_setups`,
   `ConfigEntryAuthFailed`, `UpdateFailed`.
3. No storage of a Felicity account password.
4. A testable demo mode that never covers up a real error.
5. Reproducible CI, documentation and release artifacts via GitHub Actions.
6. Clear, honest documentation of the cloud API limits.
7. Guarded control of the device settings (`operatedMode`, SOC and
   current limits) via HA entities — on by default, masters/stand-alone only,
   with rate limit, local validation and read-back.
8. An optional local Modbus-TCP data source behind the same `FelicitySnapshot`
   interface. The setup dialog collects IP/port per inverter and the integration
   owns the connection (no YAML hub needed); devices sharing a plant name are
   merged into one plant, with per-device and per-plant coordinators. See
   `docs/MODBUS_DESIGN.md`.

### 1.2 Non-goals

- Automatic or unattended writing; every write is triggered by an explicit
  entity change or service call.
- Writing to slaves or battery packs.
- Scanning the whole Modbus unit range automatically; units are added explicitly.
- Energy balance sensors directly from accumulated cloud fields (the current
  kWh sensors are integrated from the power values).
- Complete mapping of all Felicity device types.
- An invented OAuth2 endpoint for Felicity.

---

## 2. Overall architecture

```text
┌────────────────────────────────────────────────────────────────────┐
│ Home Assistant                                                     │
│                                                                    │
│  config_flow.py ──validates──► api_cloud.FelicityApiClient         │
│        │                              │                            │
│        │ creates entry                │ aiohttp                    │
│        ▼                              ▼                            │
│  __init__.py ──creates──► coordinator.py ──polls──► Felicity Cloud │
│        │                              │                            │
│        │ runtime_data                 │ FelicitySnapshot           │
│        ▼                              ▼                            │
│  sensor.py ──20 × CoordinatorEntity─► HA State Machine             │
└────────────────────────────────────────────────────────────────────┘
```

### 2.1 Layers

| Layer | File | Responsibility |
| --- | --- | --- |
| Metadata | `manifest.json` | HA discovery, version, IoT class |
| Constants | `const.py` | Keys, API paths, defaults, entity keys |
| Cloud access | `api_cloud.py` | HTTP, auth headers, envelope, parsing, demo |
| Coordination | `coordinator.py` | 60 s polling, energy integration, error translation |
| Energy | `energy.py` | Persistent kWh integrators, store, gap handling |
| Write rules | `controls.py` | Role guard, rate limit, range validation |
| Lifecycle | `__init__.py` | Create client/coordinator/energy tracker, persist token |
| Setup | `config_flow.py` | UI flow, login validation, reauth/reconfigure, options |
| Presentation | `sensor.py`, `number.py`, `select.py` | Entities, units, device class, DeviceInfo |
| Texts | `strings.json`, `translations/` | EN source, EN/DE translations |

`api_cloud.py` is deliberately independent of HA: it receives an
`aiohttp.ClientSession` and a `FelicityClientConfig`. That makes parsing
and HTTP errors testable without a running HA instance.

---

## 3. Data flow of a poll

```text
Coordinator (every 60 s)
  └─ client.async_get_snapshot()
       ├─ async_get_device_power(sn)      GET /openApi/data/devicePowerData/{sn}
       ├─ async_get_device_basic(sn)      GET /openApi/data/deviceDataBasic/{sn}
       ├─ async_get_device_setting(sn)    GET /openApi/cmd/deviceSetting/{sn}
       ├─ async_get_device_temperature()  GET /openApi/data/deviceDataHistory/{sn}
       │    (workMode, deviceDataTime, temperatures)
       ├─ async_get_device_warns(sn)      GET /openApi/data/deviceDataWarn/{sn}
       ├─ _snapshot_from_open_api(...)    pure mapping function
       └─ FelicitySnapshot
            └─ CoordinatorEntity.native_value
```

### 3.1 Order and failures

The legacy `/device/**` endpoints were withdrawn by the vendor on 2026-12-08
("Home Assistant can only use the API on this document"), so the poll is a pure
Open API read.

- `devicePowerData` is mandatory: without it there is no live value.
  A rejection (`401`/`403`/`code 998`) means the account is not enabled for the
  Open API → `FelicityNoDataError` (entities `unavailable`), never a reauth loop.
- A regular `devicePowerData` answer without current values (offline device or
  between uploads) is a temporary state: the poll reports
  `FelicityNoDataError` and the entities stay `unavailable`. During setup the
  config flow accepts such a plant and creates the entry, and the entry setup
  loads it with `unavailable` entities instead of staying in setup retry; only
  a rejected endpoint (`FelicityOpenApiDisabledError`) blocks it. The
  coordinator keeps polling, so the entities fill in as soon as the device
  reports values. No values are invented.
- The diagnostics (`deviceDataBasic`, `deviceSetting`), the history and the
  warnings degrade per endpoint: a rejection is remembered for the session, one
  warning is logged, and the affected sensors stay `unknown` while the live
  values keep updating.
- Connection errors, `429` and `5xx` fail the whole poll
  (`UpdateFailed`, all entities `unavailable`) — there is deliberately no
  fallback to the last value (AGENTS.md 3.1).
- `_snapshot_from_open_api()` maps the records: `pvPower` → solar, `emsPower` →
  battery (positive = charging), `gridPower` with the `ctPower` replacement →
  grid, `meterPower` → house load, `emsSoc` → state of charge, and
  `workMode`/`deviceDataTime` from the history → running state and report
  timestamp. A missing value stays `None`; nothing is defaulted to `0`.

---

## 4. Cloud API contract

### 4.1 Basic data

| Property | Value |
| --- | --- |
| Node (`server` in the entry) | `international` (default) or `europe`; the node decides both hosts below and is part of the `unique_id` |
| Base URL (all `/openApi/**` calls) | International: `https://open-api.felicitysolar.com`, Europe: `https://open-api-eu.felicitysolar.com` |
| Legacy base URL (unused, kept for compatibility) | International: `https://shine-api.felicitysolar.com`, Europe: `https://shine-api-eu.felicitysolar.com` |
| Auth header (data calls) | `Authorization: Bearer_<token>`; login and refresh send no auth header |
| Additional headers | `lang: en_US`, `Lang: en_US`, `X-User-Permission: HomeAssistant`, `Node: INT`/`EU`, `Accept: application/json` |
| Success envelope | `{ "code": 200, "message": "...", "data": ... }` |
| Success codes | `200`, `0`, `1000000` |
| Auth error codes | `401`, `403`, `4010000`, `1000004`, `1000005`, `998` (Open API, despite HTTP 200) |

The envelope parser additionally accepts `success: false` and
`msg` instead of `message`. Error messages are mapped to auth, API or
connection errors.

### 4.2 Endpoints used

Which endpoints the integration calls, what it sends, which fields it reads
and how far the Open API endpoints are implemented are all collected in
[`reference/api-endpoints.md`](reference/api-endpoints.md) (EN, with a German
translation under `de/reference/api-endpoints.md`) — including the host per
call. This page deliberately does not repeat the list, so that the two do not
drift apart.

The login is a single call: the account password is RSA-encrypted and sent to
`/openApi/sec/login` on the node's `open-api` host. The password is only
transmitted, never stored or logged. The host and the `Node` header come from
the node stored in the entry (`resolve_server()`/`node_code()` in `const.py`):
an entry without the `server` key — every entry written before 0.15.0 — keeps
the International hosts, so the node selection changed nothing for existing
installations.

### 4.3 Field mapping

The mapping is tolerant of upper/lower case, underscores and
known aliases (`_Lookup` normalises to lowercase alphanumerics).

| Target | Preferred fields | Fallback |
| --- | --- | --- |
| Solar | `pvTotalPower`, `pvPowerTotal`, `pvPower`, `totalPvPower`, `solarPower`, `ppv` | sum of `pv1Power`…`pv4Power` |
| SOC | `emsSoc`/`emsSoc2`, `bmsSoc`, `BMSSOC`, `battSoc`, `batterySoc`, `batterySOC`, `soc` | battery enrichment (only batteries of the same plant) |
| Battery power | `emsPower` (EMS/T-REX total) | `batteryCharging − batteryDischarge`, as long as both channels are non-negative; otherwise `bmsPower`, `batteryPower`, `battPower`, finally `battVolt × battCurr` with `bmsChargingState` |
| Grid power | `acTtlInPower`/`acTtlInpower`/`totalAcTtlInPower` (negative = export) | `ctPower`/`gridCtPower` when the total is 0 or missing (customer rule "CT replaces a 0"); after that the alias reserve `gridPower`/`gridMeterPower`/`totalGridPower`/`acMeterPower`; finally `gridImportPower - gridExportPower` (only when both are present) |
| Home load | `meterPower` (flow in W, snapshot in kW) | sum `homeLoadPowerL1`…`L3` (W) |
| Faults | `warringName`, `warringType` (`F`/`W`), `warnCode`, `dataTimeStr`, `timeZone` from `deviceDataWarn` | – (no error code catalogue needed) |
| Temperatures | `tempMax`/`tempMin` (heat sink/ambient of the inverter) from `deviceDataHistory`, °C | – |
| Firmware / rated power | `firmwareVersion`, `ratedPower` (kWp) from `deviceDataBasic` | `hardwareVersion` only in `devices/list` |
| Timestamp | `dataTimeStr`, `dataTime`, `lastUpdateTime`, `updateTime` | – |
| Work Mode | `workModeStr`; otherwise label for `workMode` (enum 0–8, e.g. 5 = "Line Mode"); otherwise `mode`, `runningMode` | – |

**Important:** A missing value becomes `None`, never `0`. Only a
`0` that was actually reported stays a `0`.

**A `null` in one response does not hide a real number from the other.** The
energy flow returns its complete key set and leaves most
fields at `null`; the device snapshot carries the values. `_Lookup` therefore
skips missing values instead of claiming the key — `null`, `""`, `"-"`,
`"n/a"`, `"unknown"`/`"offline"` (the `NUMBER_SENTINELS` from `parsing.py`).
Numbers and booleans remain values: a reported `0` and a `false` are
data, not a gap.

**CT 0 means "no measurement yet".** If the energy flow reports `ctPower: 0`,
the mapping first looks for the snapshot value and then for the alias
`gridCtPower`. If nothing is found there either, **no** `0` is invented, but
`unknown` — the counter value alone then decides. This means the
customer rule "CT replaces a 0" also applies when the CT only appears in the
snapshot.

**Units:** The energy flow (`/device/get_energy_flow2`) reports watts. The
sum fields of the device snapshot report kilowatts — in the portal
`meterPower`, `ctPower`, `acTtlInPower`, `totalConsumPower` and `loadPower`
appear as "kW", while the phase fields next to them are watts (`meterPower`
24.34 kW next to `meterPowerL1` 8030 W). Only the
fields actually used `meterPower`, `ctPower` and `acTtlInPower`/`totalAcTtlInPower`
are reliably confirmed and therefore scaled
(via `_watts_from_flow_then_snapshot()`). Less
certain aliases (`gridPower`, `gridMeterPower`, `totalGridPower`, `acMeterPower`, `gridCtPower`)
are read unchanged as watts: a wrong factor of 1000 would be worse than
the previous assumption. Phase and individual values are never scaled.

Since the legacy endpoints were withdrawn (2026-12-08), `_snapshot_from_open_api()`
maps the documented records directly:

| Target | Open API source | Behaviour |
| --- | --- | --- |
| Solar | `devicePowerData.pvPower` | missing stays `None` |
| Battery power | `devicePowerData.emsPower` | positive = charging; missing stays `None` |
| Grid power | `devicePowerData.gridPower` | `ctPower` replaces `0`/missing; the resolved value also feeds the import/export channels of the energy counters |
| House load | `devicePowerData.meterPower` | missing stays `None` |
| SOC | `devicePowerData.emsSoc` | shown as reported; a `0` is a real `0 %` |
| Device status | `deviceDataBasic.status` | `FT`/`NM`/`AL`/`OL`/`NR` → `fault`/`normal`/`alarm`/`offline`/`inventory` |
| Settings | `deviceSetting.*` | display-only sensors, no validation |
| Work mode, timestamp | `deviceDataHistory.dataList` | `workMode` (numeric enum → `WORK_MODE_LABELS`) and `deviceDataTime` (device local time); vendor answer 2026-12-09 |
| Day energy (6 channels) | `plantDataEnergy` / `deviceDataEnergy` | `generateEnergy`, `gridInput`, `feedOutput`, `batCharEnergy`, `batDisEnergy`, `gridTiedEnergy`; `state_class: total` + local-midnight `last_reset` |

### 4.4 Signs

- Battery: `positive = charging`, `negative = discharging`.
- Grid: configurable.
  - `positive_import` (default): `positive = import`.
  - `positive_export`: the sign is inverted at the end.
- Solar: always positive.

The battery direction is first derived from the EMS total `emsPower`
(in parallel/T-REX systems the only reliable value: their channels arrive
signed, e.g. `batteryCharging = -200` and `batteryDischarge = -200`
when discharging at 0.4 kW). Otherwise `charge - discharge` applies for two
non-negative channels. If one of the two channels is missing, it is assumed
to be `0`, because the channels are direction-bound by definition. If
both are missing or the channel pair is unusable, a signed value or
`Voltage × Current` is used. If neither is available,
the sensor stays `unknown`.

### 4.5 Known quirks

- `BMSSOC=0` can mean "not available" on certain firmware versions.
  The integration still adopts the value as a real `0`, because discarding it
  across the board would obscure a genuine deep discharge. The
  battery enrichment only applies when the value is `None`.
- `Temperature=-100` is not used as a measurement (no temperature sensor
  in v0.2.x).
- The cloud does not update live values every second. Polling below
  60 seconds is therefore not recommended and is only allowed in the options
  flow from 30 seconds.

---

## 5. Authentication

### 5.1 Two modes

Felicity publishes **no** OAuth2 authorisation server. Instead of faking
one, the integration signs in to the Open API with the real
account credentials and stores only the resulting tokens.

| Mode | Credentials | Password stored? | Refresh? | Purpose |
| --- | --- | --- | --- | --- |
| `demo` | none | no | no | previews, development, CI |
| `login` | e-mail + password | no | yes | normal production case |

### 5.2 Login mode

1. The first dialog only asks for the **connection type**
   (`config_flow.py::async_step_user`); **Felicity Cloud** continues to
   `async_step_cloud_login`, which asks for the node, the authentication method
   and the credentials. **Local TCP** continues to `async_step_tcp_device`
   instead (see `docs/MODBUS_DESIGN.md` §6). Reauth and reconfigure keep the
   shorter credentials form (`async_step_login`) because the node comes from the
   entry.
2. `async_login()` sends a single `POST /openApi/sec/login` to the node's
   `open-api` host with the **RSA-encrypted account password** (PKCS#1 v1.5,
   Felicity's public key) and receives the token pair plus both expiry times.
   Felicity withdrew the former first step `POST /userlogin` on 2026-12-08
   ("due to interface security concerns … roll back to the initial version").
3. The password is encrypted before it leaves the process, never stored and
   never logged.
4. A real `FelicityApiClient` is built from the tokens; a live call
   (`async_get_snapshot()`) validates the credentials before the entry is
   created.
5. `unique_id` is a SHA-256 fingerprint of the API base URL and the user name —
   deliberately **not** of the access token, which changes on every login. The
   detected serial number ends up in `device_sn`, so that the entry stays bound
   to the verified device.
6. The token is stored in the config entry (HA does not encrypt the
   `.storage` file, but protects it through file permissions).

The flow asks for **no** device name and **no** area: that is
Home Assistant's own "Name and assign" dialog, which appears automatically
after the entry is created. A step of its own would collect the same value
twice.

### 5.3 Token renewal

- `POST /openApi/sec/refreshToken` (on the Open API host) renews the
  access token 60 seconds before expiry, without reloading the config entry.
- If the expiry time is missing from the login response, no proactive refresh
  is possible; then the first 401 leads to the reauth flow.
- Only 401/403 mean "reauth required". 5xx and timeouts are
  connection errors (`UpdateFailed`), 429/other 4xx API errors — they must
  not trigger a reauth flow.

### 5.4 Reauth

- `ConfigEntryAuthFailed` from the coordinator starts the HA reauth flow.
- Login mode: sign in again with e-mail and password.
- Demo: `reauth_not_supported`.

### 5.5 Demo fallback rule

`create_api_client()` returns the demo client **only** when
`auth_mode == demo`.

A login entry without a usable token uses the real client; the call
fails with `FelicityAuthError`, the coordinator raises
`ConfigEntryAuthFailed` and HA starts the reauth flow. Simulated values are
never produced for a configured account.

---

## 6. Coordinator and error strategy

```python
class FelicityDataUpdateCoordinator(DataUpdateCoordinator[FelicitySnapshot]):
    update_interval = timedelta(seconds=scan_interval)
    always_update = False
```

| Exception | HA behaviour |
| --- | --- |
| `ConfigEntryAuthFailed` | reauth flow, entities become unavailable |
| `UpdateFailed` | logger + all entities unavailable |
| unexpected exception | is logged and translated into `UpdateFailed` |

`always_update=False` prevents unnecessary state writes when a
snapshot has not changed.

### 6.1 Why no stale-data fallback?

An old value displayed as current can trigger an automation
that is based on a state long gone. `unavailable` is
visible, honest and cleanly handled by HA automations.

### 6.2 Energy counters, day/month boundaries and persistence

The six energy channels prefer **native day and month counters**:

- Cloud: `plantDataEnergy` (plant aggregate) or `deviceDataEnergy`
  (selected inverter) for the current day's `generateEnergy`, `gridInput`,
  `feedOutput`, `batCharEnergy`, `batDisEnergy` and `gridTiedEnergy`. The
  cloud has no month counters, so the month value is the sum of the measured
  day totals of the current month (persisted per day in `.storage`; missed
  days are absent rather than extrapolated).
- Local TCP (IVGM8K): the day registers (`0x11B1`, `0x11B6`, `0x11BB`,
  `0x11C0`, `0x11C7`, `0x11CC`, `0x11DB`, `0x11E0`, `0x11F4`) and the month
  registers (`0x11B2`, `0x11B7`, `0x11BC`, `0x11C1`, `0x11C8`, `0x11CD`,
  `0x11DC`, `0x11E1`, `0x11F5`), scale `0.1 kWh` (mapping sheet `HomeAssistant
  ModbusTCP协议 V1.1`, 2026-12-29). Some IVGM6K firmware returns a corrupt
  high word in `0x11F5`/`0x11F6` (3208 -> 21,027,426.8 kWh) and in the
  lifetime counter `0x11AF`/`0x11B0` (93,404,065.9 kWh), so snapshot
  validation rejects values above 100,000 kWh (or above the lifetime counter
  when that one is plausible). On rejection the tracker falls back to summing
  the measured day totals (persisted in `.storage` across restarts). These blocks are optional
  and probed once per device: a Modbus exception response removes only that
  channel's block, so older gateways keep polling their base registers. If a
  device refuses the day/month blocks but still serves the lifetime counters
  (`0x1195`–`0x11B0`), the tracker derives day/month deltas from those counters
  using persisted baselines (last lifetime value before local midnight / first
  of the month). A channel with neither day/month registers nor a lifetime
  counter stays `unknown`; it is never replaced with integrated power or a `0`
  substitute.

When native counters are available, the entities use
`state_class: total` with `last_reset` set to local midnight (day) or the
first of the current month at local midnight (month). Home Assistant's
statistics `change` is then the difference since that explicit boundary, so a
missed 00:00 poll or a multi-day outage cannot corrupt the daily/monthly
delta. Totals are also persisted in
`.storage/felicity_energy.<entry_id>.energy` (data epoch 8, clearing the
older `total_increasing` series) and survive a restart. The automatic
dashboard charts use the custom `felicity-energy-bar-card`: finished days and
months come from the `state` statistic of the long-term statistics (the counter
value at the end of the period), while the current day/month is the live entity
state. This keeps today's bar equal to the entity value even though the
recorder only compiles the hourly long-term statistics after the full hour, and
a newly added entity shows its bar immediately. On the power-integration
fallback (`total_increasing`) the card shows the daily/monthly `change` from the
statistics instead, and derives the current period from the live cumulative
value.

If neither a day nor a month counter is available, `energy.py` falls back to
integrating power with the trapezoidal rule:

```text
kWh += (P_prev + P_now) / 2 × Δt_h / 1000
```

- On this fallback path the entities switch back to
  `state_class: total_increasing` and expose no `last_reset`, because the
  accumulated value has no real reset boundary.
- A missing power value pauses only that channel; no
  energy is invented.
- If the gap is larger than `max(300 s, poll interval)`, the
  integration is restarted. A long HA outage is not bridged with the old
  power value.
- Grid power is split internally into import/export, battery power into
  charge/discharge. The user sign convention affects
  only the display of the power sensors, not the energy counters.
- When the config entry is removed, the store is deleted.

---

## 7. Entity design

### 7.0 Account, plants and coordinators

A config entry stands for an **account** (credentials, tokens, options); for each
**plant** there is a subentry (`plant_id`, `plant_name`, `device_sn` of the
master/stand-alone, `device_model`). There is **one** client per account (one
token lifecycle) and **one coordinator per subentry**; the entities of a
subentry carry `unique_id = f"{subentry_id}_{key}"` and their own HA device
(`identifiers={(DOMAIN, f"{entry_id}:{plant_id}")}`). Power and SOC come from
the plant aggregate (`plantPowerData`), the diagnostics from the master
device.


### 7.1 Sensors

| Entity Key | Name (EN) | Unit | Device Class | State Class |
| --- | --- | --- | --- | --- |
| `solar_generation_power` | Solar generation power | `W` | `power` | `measurement` |
| `battery_soc` | Battery state of charge | `%` | `battery` | `measurement` |
| `battery_power` | Battery charge/discharge power | `W` | `power` | `measurement` |
| `grid_power` | Grid import/export power | `W` | `power` | `measurement` |
| `home_power` | House load | `W` | `power` | `measurement` |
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

On the power-integration fallback all twelve entities report
`total_increasing` without `last_reset`.

Sixteen further sensors are pure diagnostic entities from the Open API
(`entity_category: diagnostic`): `collector_sn`, `device_status`,
`device_model`, `operated_mode` (ENUM), `grid_auto_start_charge_soc`,
`grid_auto_exit_charge_soc`, `gen_auto_start_charge_soc`,
`gen_auto_exit_charge_soc`, `battery_max_charged_current`,
`battery_max_discharge_current`, `firmware_version`, `rated_power` as well as
`heat_sink_temp`/`ambient_temp`. The two temperature sensors read
`tempMax`/`tempMin` from `deviceDataHistory`; according to the customer
confirmation of 2026-11-19 this is the heat-sink or ambient temperature of the
inverter. `devTempMax`/`devTempMin` are not provided by the T-REX; migration 5
removes the earlier `inverter_temp_*`/`battery_temp_*` entities.
The complete table is in
[`reference/sensors.md`](reference/sensors.md).

- `native_unit_of_measurement` is `W` for power and `kWh` for energy.
  HA can display `kW` in the UI; the native unit is kept for stable
  statistics.
- `suggested_display_precision`: 0 for power, 1 for SOC, 3 for energy.
- `_attr_has_entity_name = True`: entity names are formed from device name +
  translation name.
- `unique_id = f"{entry.entry_id}_{key}"`: stable across reloads and renames.
- Icons are direction-dependent:
  - Battery: `battery-arrow-up` (charging), `battery-arrow-down` (discharging).
  - Grid: `transmission-tower-import` / `-export`.
  - Unknown: `battery-unknown` or `transmission-tower-off`.
- `extra_state_attributes`: `last_reported`, `work_mode`, `device_sn`,
  `source` — plus `open_grid_power_w` on `grid_power` (resolved
  Open API value) and `open_battery_soc` on `battery_soc` (raw `emsSoc`).

### 7.2 Device registration

All twenty-eight entities belong to one device:

```python
DeviceInfo(
    identifiers={(DOMAIN, serial or entry_id)},
    name=entry.title,
    manufacturer="Felicity Solar",
    model="Hybrid inverter (Felicity Cloud)",
    serial_number=serial,
    configuration_url="https://github.com/felicity-solar/ha-felicity",
)
```

The serial number comes from the device actually used
(`client.resolved_device_sn`), not from a static config value. That makes
auto-detection work even without a configured SN.

### 7.3 Availability

`CoordinatorEntity.available` is automatically `False` when the last poll
failed. In addition, `native_value` returns `None` when an
individual measurement is missing. HA then shows `unknown` (not `unavailable`).

### 7.4 Automatic dashboard

`dashboard.py` creates one Lovelace dashboard in the sidebar per plant subentry;
`create_dashboard` switches the dashboards off. The legacy aggregated "(all
plants)" dashboard and the Plant tab were removed on 2026-12-17 (customer
feedback: they showed the selected inverter/host values or wrong summed grid and
SOC values). The configuration is built from the entity registry, so that
renames are followed; a missing entry falls back to the default ID and is noted
in the debug log.

Three views show the device sensors (the `plant_*` sum sensors stay available as
entities, not in the dashboard); with active controls a fourth is added:

| View | Content |
| --- | --- |
| Overview | tiles (solar/battery/grid/home load/SOC/fault), live list, 24 h power and SOC, device attributes (`work_mode`, `last_reported`, `source`, `device_sn`) |
| Energy | six kWh counters, daily (7 days) and monthly bars (12 months), power balance (7 days) |
| Diagnostics | device rows, SOC and current limits as gauges, complete list of the ten Open API sensors; the view is read-only |
| Controls (optional) | operating mode and the six writable limits; only with `enable_controls` |

Only standard HA cards are used; missing values stay
`unknown`, the dashboard invents no zero. The test
`tests/test_dashboard.py` derives the sensor list from `sensor.SENSORS`, so that
a new sensor does not go missing unnoticed.

### 7.5 Write path (controls, on by default)

The control is **active** by default (option `enable_controls`, switchable off)
and adds one `select` (`operated_mode`) and six `number` entities per plant:

| Entity | Field | Range (fallback) |
| --- | --- | --- |
| `select.operated_mode` | `operatedMode` | 0/1/2/4 |
| `number.grid_auto_start_charge_soc` | `gridAutoStartChargeSoc` | 0–100 % |
| `number.grid_auto_exit_charge_soc` | `gridAutoExitChargeSoc` | 5–100 % |
| `number.gen_auto_start_charge_soc` | `genAutoStartChargeSoc` | 0–100 % |
| `number.gen_auto_exit_charge_soc` | `genAutoExitChargeSoc` | 5–100 % |
| `number.battery_max_charged_current` | `batteryMaxChargedCurrent` | 0–55 A |
| `number.battery_max_discharge_current` | `batteryMaxDischargeCurrent` | 0–55 A |

In the dashboard the custom card `felicity-controls-card` keeps the changes
locally and only sends them on a click on **Save** via the service
`felicity_energy.set_settings`; all changed fields go out in **one**
request.

A service call runs through `controls.DeviceWriteController`:

1. Read the current value (`GET deviceSetting/{sn}`). If it is already set,
   nothing happens — no POST, no limit consumed (customer answer 4.2:
   "read first, write later"). If reading fails, the write is
   aborted.
2. Check the role (`devices/list`, cached for 5 min) — only `MASTER`/`STANDALONE`,
   everything else is rejected with `WriteRejected`.
3. Check the range: `deviceSetting/params` (`rang`, cached for 1 h) takes
   precedence; without a response the documented fallback ranges apply. The slider limits
   of the `number` entities come from the same response during setup.
4. Check the rate limit (2 writes/60 s/device) — the attempt counts even
   if the POST fails.
5. `POST /openApi/cmd/deviceSetting` with `{"deviceSn": …, "content": {field}}`.
6. After 30 s `coordinator.async_request_refresh()`. The entity **never**
   sets an assumed value; if the read value stays the same, the write
   failed.

The mode labels come **primarily from the device**: `deviceSetting/params`
returns an enum for `operatedMode` (`"0:Selling First 1:Zero Export To Grid
Port …"`), which the parser splits into codes and labels. Only when this response is
missing does the confirmed family profile apply (`families.py`, currently T-REX/IVGM);
without either, no select is created, but a repair issue
(`unknown_device_family`) with model and serial number. The number entities
remain, because field names and semantics are family-independent (only the ranges
differ, and those also come from `params`).

The controller lives in `entry.runtime_data.writes` and is therefore shared
across the account. Local TCP devices use the same entities and the same
`felicity-controls-card`; their ranges and mode labels come from the verified
register profile (`modbus_profiles.py`), and a plant with several inverters
gets one Controls view per writable device targeting its `device_key`.
IVGM8K declares the single-unit `standalone` role because its protocol has no
role register. The demo instance accepts writes and keeps them for the read-back,
so that the PR environment shows the entities without controlling a real device.

---

## 8. Config flow as a state machine

```text
user (node + method + credentials, one dialog)
 ├─ demo ───────────────────────────────────────────► create_entry
 └─ login ──valid──► plants (only 2+ plants) ──► dashboard ──► create_entry
       │                └─ 1 plant ──► dashboard (auto-selected)
       └─ invalid ──► user (errors)

reauth ──► reauth_confirm ──► login ──► update_reload_abort
```

After `create_entry` Home Assistant shows its own
"Name and assign" dialog (device name, area). The flow itself does not collect these
values.

### 8.1 Validation

Every real mode calls a real `async_get_snapshot()` before creating the
entry. As a result, the following errors become visible in the UI right away:

- `invalid_auth` – credentials rejected (business codes of
  `/openApi/sec/login`: unknown account, wrong password, missing credentials),
- `server_upgrade_required` – the cloud refused this client generation
  (`1006062`), e.g. a wrong node,
- `required` – a credential field was left empty in the merged form,
- `cannot_connect` – timeout/DNS/5xx,
- `no_data` – auth ok, but no measurements,
- `api_error` – unexpected API response,
- `unknown` – anything else (with a log entry).

A rejected login is additionally logged with the API code and message
(without credentials), so that an "API error" does not stay untraced again.

### 8.2 Duplicates

The `unique_id` is a stable, non-reversible fingerprint of the base URL
and the user name — deliberately not the serial number and not the access token.
The serial number is stored in `device_sn`. The base URL is part of the seed, so
the same e-mail may hold one entry per node: the account is the same only within
one node.

One exception: anyone who created two entries for the same account following
the old guide keeps their old ID on the second entry. Pulling both onto the same
fingerprint would make them indistinguishable; instead the log
recommends removing the duplicate.

Reconfiguring is explicitly a **re-login for the same account**. A different
account is aborted with `account_change_not_supported`: entity IDs
and the persisted kWh counters hang off the entry, an account change would
inherit the history of the old inverter. For the same reason reauth and reconfigure skip the node step
entirely and read the node from the entry: a re-login cannot move the account to
the other one.

### 8.3 Options

The options flow changes:

- `scan_interval` (30–900 s),
- `grid_power_sign`,
- `create_dashboard`,
- `enable_controls` (writing entities, on by default).

The values are merged with `entry.data`; options take precedence.
The update listener reloads the entry, unless it is a
token update of the client.

### 8.4 Device selection

After login the flow shows the step **"Select inverter"**. Offered
are stand-alone inverters and — within a plant with several
inverters — only the devices with `mstSlv = 1` (master). Slaves do not appear
in the list; the monitoring shows exclusively the data of the selected
device. The first entry of the account is **never** connected automatically. The selection ends up as `device_sn` in the entry and is part of the
`unique_id`, so that several inverters of the same account get their own entries.

`Reconfigure` stays a pure re-login for the same device: the flow
skips the selection step, because the entry is already bound to a serial
number.

Two edge cases deliberately stay conservative until Felicity confirms the
semantics of `mstSlv`:

- If a plant with several inverters carries the master/slave marker,
  but **no** device has `mstSlv = 1`, the whole group is offered with a
  warning instead of blocking setup — the field semantics have not yet been
  officially confirmed by Felicity. If the marker is missing entirely, the same
  applies. If only some of the devices carry the marker and there is a master,
  the marked ones are authoritative.
- If the selection does not recognise a known inverter type, it falls back to offering
  all non-battery devices and logs this, so that an unknown
  model does not block setup.
- If the master is missing from the device list because of pagination, a single
  device with `mstSlv = 0` can count as stand-alone. This is logged as well.

---

## 9. Demo simulation

The demo client is deterministic and physically plausible:

- Daily curve of solar power via `sin(π · (hour − 6) / 12)`.
- Cloud factor via a slow sine function.
- Home load with a morning and an evening peak.
- Battery SOC is integrated over time (5.12 kWh capacity).
- Charge/discharge power is limited by the remaining capacity,
  so that the SOC does not jump.
- When the battery is full, surplus is exported.
- `source="demo"` and `device_sn="DEMO-FELICITY-0001"` make the origin
  visible in every sensor attribute.

The demo client is **never** used as a fallback for a failed real
connection.

---

## 10. Test strategy

### 10.1 Unit tests (`tests/test_api_cloud.py`)

- Envelope success, API error, auth error.
- Real Felicity sample (`pvTotalPower=110`, `battSoc=22`,
  `batteryDischarge=31`, `meterPower=0`).
- Missing values stay `None`.
- `BMSSOC=0` quirk.
- Sign conversion for grid and battery.
- Battery enrichment via `BP` devices.
- Token refresh, `expires_in`, callback.
- Demo client: SOC limits, source, plausible values.
- Factory: demo only without credentials.

### 10.2 Config flow tests (`tests/test_config_flow.py`)

- Demo entry.
- Login validation (success, auth error, connection error).
- Duplicate abort.
- Reauth updates the entry.
- Options flow.

### 10.3 Coordinator/sensor tests

- 60 s interval.
- `ConfigEntryAuthFailed` on auth error.
- `UpdateFailed` on connection error.
- All ten sensors with units and device classes.
- Missing individual value → `unknown`.
- Cloud outage → all `unavailable`.
- Device registration.
- Unload removes entities.

### 10.3a Energy tests (`tests/test_energy.py`)

- The first poll only sets the baseline.
- Trapezoidal rule for solar, grid import, grid export.
- Battery is split into charging/discharging.
- Missing values pause the integration.
- Long gaps are not extrapolated.
- Totals survive save/load (restart).
- The store is deleted when the entry is removed.

### 10.4 Windows peculiarity

The HA test plugin disables sockets globally. Windows' ProactorEventLoop
needs a socket pair for its self-pipe, however. `tests/conftest.py`
therefore disables `pytest_socket.disable_socket` **only under Windows**.
Under Linux (CI) the protection stays active. The stubs `fcntl.py` and
`resource.py` exist only in the local `.venv` and are not committed.

### 10.5 Current status

The suite runs on every push and pull request; the `tests` job of the CI
workflow reports the current number of passed tests. The live tests stay skipped
unless `FELICITY_TOKEN_SINGLE`/`FELICITY_TOKEN_MASTER` are set. `ruff check` and
`ruff format --check` run in the same job with no entries on the ignore list
beyond the CJK punctuation rule for `dashboard.py`.

---

## 11. CI/CD topology (GitHub Actions)

```text
Push / Pull Request / Tag v*
        │
        ▼
GitHub Actions (ubuntu-latest, Python 3.13)
        │
        ├─ ci.yml ─────────────► check_repository.py + Ruff + pytest
        │
        ├─ docs.yml ───────────► mkdocs build --strict ─► GitHub Pages
        │
        └─ release.yml (tag v*) ► check versions, Ruff, pytest,
                                  build felicity_energy.zip,
                                  publish GitHub Release + asset
```

### 11.1 CI

`.github/workflows/ci.yml` runs on push and pull request against `main`:

1. Checkout and Python 3.13 setup.
2. `pip install -r requirements_test.txt`.
3. `python scripts/check_repository.py`.
4. `python -m ruff check .` and `python -m ruff format --check .`.
5. `python -m pytest -q`.

The tests run on Linux, so that `fcntl`/`resource` really exist and
the socket protection stays active. Live tests stay skipped unless
`FELICITY_TOKEN_SINGLE`/`FELICITY_TOKEN_MASTER` are set.

### 11.2 Documentation

`.github/workflows/docs.yml` builds the MkDocs site with
`mkdocs build --strict` and deploys it to GitHub Pages via
`actions/configure-pages`, `actions/upload-pages-artifact` and
`actions/deploy-pages`. The public URL is
<https://felicity-solar.github.io/ha-felicity/>. GitHub Pages must be enabled
in the repository settings with source "GitHub Actions".

---

## 13. Release process

### 13.1 Versioning

Four places must match:

1. Git tag `v0.4.0`
2. `custom_components/felicity_energy/manifest.json` → `"version"`
3. `custom_components/felicity_energy/const.py` → `VERSION`
4. `pyproject.toml` → `[project].version`

The release workflow aborts on a mismatch.

### 13.2 Sequence

```text
git tag v0.19.1
git push origin v0.19.1
        │
        ▼
release.yml
  1. Checkout
  2. Check versions (--expected-version from the tag)
  3. Tests + Ruff
  4. Build ZIP: integration files at the ZIP root
  5. Create (or update) the GitHub Release
  6. Upload/replace the felicity_energy.zip asset
```

### 13.3 ZIP structure

```text
felicity_energy.zip
├── __init__.py
├── api_cloud.py
├── config_flow.py
├── const.py
├── coordinator.py
├── energy.py
├── manifest.json
├── sensor.py
├── strings.json
└── translations/
    ├── en.json
    └── de.json
```

HACS `zip_release` extracts the asset directly into
`custom_components/felicity_energy/`, so the integration files must be at the
ZIP root (no extra `felicity_energy/` folder). Manual installation extracts the
ZIP contents into `custom_components/felicity_energy/`.

### 13.4 Idempotence

`gh release view` decides whether to create or edit the release;
`gh release upload --clobber` replaces an existing asset of the same name.
A repeated workflow run creates no duplicates.

---

## 14. Operation and runbook

### 14.1 Logs

| What | Where |
| --- | --- |
| HA core log | **Settings → System → Logs** (or `home-assistant.log` in the HA config) |
| GitHub Actions | Repository → Actions → workflow run |
| Integration | logger `custom_components.felicity_energy` |

### 14.2 Common problems

| Symptom | Cause | Fix |
| --- | --- | --- |
| All sensors `unavailable` | cloud unreachable, token expired | check the log; start reauth |
| `invalid_auth` during setup | credentials rejected | check e-mail/password; for an existing entry use **Reconfigure** |
| `no_data` | the account returns no values for the SN | check SN/plant ID |
| `unknown` on one sensor | field missing from the response | not an error; the cloud does not provide the value |

---

## 15. Security model

| Risk | Measure |
| --- | --- |
| Account password leak | the password is never collected or stored |
| Token leak in logs | tokens are not logged; error messages only name the HTTP status |
| Unauthorised release upload | `GITHUB_TOKEN` with contents: write, only in the release job |
| Untrusted PR code | CI checks run with read-only permissions; no secrets in pull requests |

---

## 16. Extension path

### 16.1 Device selection instead of plant selection (V1.6)

Target picture according to requirement V1.6: users select **devices**, not plants.

```text
Config entry "Felicity Energy" (account + inverter)
└─ HA device: inverter (serial number, model, online)
   ├─ live and energy sensors of this device
   └─ later: control via the master, affects the whole group
```

- One config entry corresponds to **one inverter**. A second
  inverter of the same account is a second entry
  (`unique_id` = account + serial number).
- Offered are stand-alone inverters and the master of a
  parallel system; slaves do not appear in the list and are not
  read along automatically via the master — the measurements apply to the
  selected device.
- There is **no aggregated view** across several devices or plants.
  Monitoring shows exclusively the data of the selected inverter.
- Control commands to a master affect the whole master-slave group —
  that concerns the later control phase, not the measurements.
- The Open API parsers for plants (`/openApi/plants/list`, `plantPowerData`,
  `plantDataEnergy`) stay in the code, but are not wired and not part of
  this extension.
- Migration: existing entries receive the new
  `unique_id` (account + serial number) in `async_migrate_entry`.

The endpoint and field details are clarified in `OPEN_API_QUESTIONS.md`. Historical
note: the parsers in `open_api.py` were created against **assumed** field names;
since 2026-11-11 the three device endpoints (`devicePowerData`,
`deviceDataBasic`, `deviceSetting`) are wired into the poll with real sample bodies
(contract §1.4/§1.5), the plant parsers still are not —
so a guessed number cannot end up in any entity.

### 16.2 Other obvious next steps

1. **Accumulated cloud energy fields** — implemented; see §6.2.
2. **Diagnostic sensors** for work mode, temperature, load.
3. **Local Modbus client** — implemented in 0.18.0; see `docs/MODBUS_DESIGN.md`.
4. **Configurable entity selection** via the options flow.
5. **`hassfest` job** in CI, as soon as an HA core checkout is available.
