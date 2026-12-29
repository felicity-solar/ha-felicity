# Open API Contract: Felicity Solar ↔ Home Assistant Integration

**Status:** Partially confirmed — §1.0 records Felicity's answers from 2026-11-03; field names for `deviceDataBasic` and `devicePowerData` are confirmed by the mapping specification of 2026-11-10; real sample bodies of 2026-11-11 are recorded in §1.4 and the second customer round in §1.5; the rest of §1.3 is still assumed  
**Date:** 2026-10-30, updated 2026-11-11  
**Scope:** Phase 1 — single inverter and master-slave group

---

## 1. Context

The Home Assistant integration currently polls three data endpoints on
`shine-api.felicitysolar.com`, plus login step 1 and `/plant/list_plant` there and
the two token calls on `open-api`:

| Endpoint | Purpose |
|---|---|
| `POST /device/list_device_all_type` | Resolve device SN and plant ID |
| `GET /device/get_energy_flow2` | Real-time power flow (system level) |
| `POST /device/get_device_snapshot` | Device-level detail and fallback values |

Authentication uses a single login (Felicity schema since 2026-12-08):
`POST /openApi/sec/login` on the node's `open-api` host with the RSA-encrypted
account password → returns the `Bearer_` token pair. The former first step
`POST /userlogin` is withdrawn ("due to interface security concerns … roll back
to the initial version") and no longer used.

**Status 2026-12-09: the legacy endpoints above are withdrawn and no longer
used.** Felicity: "Home Assistant can only use the API on this document" — the
integration reads everything from `/openApi/**` (see §1.5/§1.6).

---


## 1.0 Confirmed contract (Felicity, 2026-11-03)

The backend team answered the open questions. These points are now confirmed and
override the assumptions in §1.3.

| Topic | Confirmed |
| --- | --- |
| Host | Historical answer (2026-11-03): `/openApi/**` on **shine-api**; superseded on 2026-12-24 by the customer decision to use **`open-api`** for all `/openApi/**` calls (`https://open-api.felicitysolar.com` / `https://open-api-eu.felicitysolar.com`) |
| Auth header | `Authorization: Bearer_<token>` (underscore) |
| Token scope | The token from `/openApi/sec/login` is only valid for paths starting with `openApi` |
| Refresh | `/openApi/sec/refreshToken` returns a **new** token; the old one is replaced |
| Numbers | Sent as **strings** |
| "No data" | `null` |
| Timestamps | Local time of the plant/device, as string |
| Pagination | `pageNum` / `pageSize`, **no total count** — "more pages" is inferred from the record count |
| Rate limit | 300 requests per minute per account |
| Plant values | `plantPowerData` / `plantDataEnergy` are already aggregated for master–slave plants |
| Plant energy | Per period (not cumulative); `timeDimension` = `day` / `month` / `year` / `total`; `dateStr` = `yyyy-MM-dd HH:mm:ss`; `dateStr`, `startTime`, `endTime` are mutually exclusive; `total` returns everything |
| Faults | `GET /openApi/data/deviceDataWarn/{deviceSn}` |
| Temperatures | `deviceDataHistory/{deviceSn}` — °C, aggregated per device |

Reference implementation by the customer:
`https://docs.apipost.net/docs/detail/533ebd61e043000?target_id=5839091f31113`
(parameter, response and sample per endpoint).

Still open and tracked in `OPEN_API_QUESTIONS.md`: fault-code table and severity,
`role` per device, hardware version, last report time, time-zone offset per
plant, sign conventions, history resolution.

## 1.1 Confirmed endpoints (customer, 2026-11-02)

Felicity confirmed the following `/openApi/...` endpoints. They are all
authenticated with the token from `/openApi/sec/login`.

| Endpoint | Purpose |
| --- | --- |
| `/openApi/plants/list` | all plants of the account |
| `/openApi/data/plantPowerData/{plantId}` | real-time power of one plant |
| `/openApi/data/plantDataEnergy` | energy of one plant (day/month/year/range) |
| `/openApi/devices/list` | inverters belonging to a plant |
| `/openApi/data/deviceDataBasic/{deviceSn}` | device basic information |
| `/openApi/data/devicePowerData/{deviceSn}` | real-time power of one device (mapping specification, 2026-11-10) |
| `/openApi/data/deviceDataEnergy` | energy of one device |
| `/openApi/data/deviceDataHistory/{deviceSn}` | real-time/history power of one device |
| `/openApi/cmd/deviceSetting/params` | settable parameters per type/subtype |
| `/openApi/cmd/deviceSetting` | write device parameters |
| `/openApi/cmd/deviceSetting/{deviceSn}` | read current remote-control settings (mapping specification, 2026-11-10) |

`/openApi/data/deviceDataWarn/{deviceSn}` from §1.0 has no path constant yet and is
listed as "not implemented" on that page.

Implementation status lives in one place:
[`reference/api-endpoints.md`](reference/api-endpoints.md) lists per endpoint
whether a parser plus tests exist, whether only the path constant exists, or whether
nothing has been started — and which fields are actually read. This document only
records what Felicity confirmed (§1.0, §1.1) and what we assumed (§1.3).

### 1.2 Open points

§1.0 answered host, auth header, token scope, refresh rotation, number format,
"no data", timestamps, pagination and the rate limit. §1.4 (2026-11-11)
confirmed the sign conventions, the absence of a device-level timestamp and
`deviceRole`. §1.6 (2026-11-12) closed the field semantics, the units of the
live endpoints, the login question, the per-account Open API enablement, the
fault question and the temperature fields. The customer also named
`open-api` as the host, but that contradicts the observed `401` on that host,
so the host stays open until it is verified live.

Still open — and tracked in `OPEN_API_QUESTIONS.md` — are: one sample with
`gridPower`/`ctPower` of opposite signs (§1.6 point 2), the `state` semantics of
`deviceDataWarn`, the per-model unit rule of `deviceDataHistory` (T-REX kW vs.
IVGM W) as soon as history power values are used, and the discrepancy between
the documented `open-api` host and the observed `401` on that host (§1.6 point
4).

Until an answer arrives, `open_api.py` parses against the aliases documented in
§1.3 and rejects unit-suffixed strings ("3.2 kW") instead of dropping the unit.

### 1.3 Assumed payload shape (mock, 2026-11-02)

Until Felicity delivers samples, `custom_components/felicity_energy/open_api.py`
parses defensively against these assumed shapes. The alias lists in that module
are the only place to change when the real bodies arrive; the tests in
`tests/test_open_api.py` pin the behaviour. The `deviceDataBasic` and
`devicePowerData` shapes below are no longer assumptions: they follow the Data
Point & Cloud API Mapping Specification of 2026-11-10.

**`/openApi/plants/list`** — list of plants, either unwrapped or inside
`data`/`data.list`/`data.records`:

| Field (first alias wins) | Type | Used for |
| --- | --- | --- |
| `plantId` / `plantID` / `plant_id` / `id` | string | subentry + unique reference |
| `plantName` / `plant_name` / `name` | string | subentry title (taken from the account) |
| `status` / `plantStatus` / `state` | `OL`/`online`/`offline`/`fault` | diagnostics sensor |
| `capacity` / `capacityKwp` | number or numeric string | capacity sensor (kWp) |
| `owner` / `ownerName` / `customerName` | string | device info |
| `installationDate` / `installDate` / `createTime` | date string | device info |
| `pvPower` / `power` | number | fallback for the live power sensor |

**`/openApi/data/plantPowerData/{plantId}`** — one object: `pvPower`,
`gridPower`, `batteryPower`, `batterySoc`, `loadPower`, `dataTime`/`dataTimeStr`.

**`/openApi/data/plantDataEnergy`** — requested with `plantId`, `type`
(`day`/`month`/`year`) and optional `dateStr`: `pvEnergyToday`,
`pvEnergyMonth`, `pvEnergyYear`, `pvEnergyTotal`, `gridImportToday`,
`gridExportToday`, `batteryChargeToday`, `batteryDischargeToday`. Values may be
numbers or numeric strings; `null` stays `None` and never becomes `0`.
The confirmed contract names the period parameter `timeDimension` and also allows
`total`; the client still sends `type` and must be aligned before this parser is
wired into the coordinator.

**`/openApi/devices/list`** — requested with `plantId`: `deviceSn`, `plantId`,
`deviceModel`, `typeCode`, `subTypeCode`, `moduleVersion`, `online`,
`ratedPower` in kWp (§1.5) and `deviceRole` (`0` stand-alone, `1` slave,
`2` master).

**`/openApi/data/deviceDataBasic/{deviceSn}`** — same object as one device, plus
`collectorSn` and `status`. `status` follows the mapping specification of
2026-11-10 (`normal` / `alarm` / `offline` / `inventory`); the customer
confirmed the portal codes on 2026-11-11 (`FT` fault, `NM` normal, `AL` alarm,
`OL` offline, `NR` inventory — §1.5), so five states are mapped including
`fault`, and the older 0/1 and `online`/`offline` spellings still work.
`ratedPower` arrives as `"16"` for an IVGM16K, i.e. **kWp**, so the parser
field is `rated_power_kwp` and feeds no entity yet. `online` is derived
only from the connection-bearing states (`normal`/`alarm`/`fault` → online,
`offline` → offline); `inventory` and unknown words leave it `None`, and an
explicit `online` field that `_as_bool` understands always wins.

**`/openApi/data/devicePowerData/{deviceSn}`** — one object with `pvPower` (W,
0–30,000), `emsSoc` (0–100 %), `emsPower` (signed: + charge / − discharge),
`gridPower` (signed: + import / − export) and `meterPower` (household load,
0–30,000 W). The real body of 2026-11-11 confirms all numbers as strings in
watts and `null` as "no data", and additionally carries `ctPower` (the CT
reading), `backupLoadPower`, `inverterPower`, `genPower`, `smartLoadPower`,
`microInvPower` and `plantId` — no entities for those; they stay in
`DevicePower.raw`. `meterPower` is the home load on this endpoint as well as on
`plantPowerData` (customer answer 2026-11-12, §1.6); the grid is `gridPower`,
with `ctPower` replacing a `0`/missing value. When the body omits `deviceSn`,
the serial from the path is used instead.

**`/openApi/cmd/deviceSetting/{deviceSn}`** — read direction, one object. The
real read body of 2026-11-11 is **flat** (no `content` envelope) with numeric
values (`"operatedMode": 1`); the `content` unwrap of the write body remains
accepted but inactive for that shape — its keys win over siblings while fields
outside it such as `deviceSn` are kept: `operatedMode` (0/1/2/4; the labels
live in `OPERATED_MODE_LABELS`), `gridAutoStartChargeSoc` (0–100 %),
`gridAutoExitChargeSoc` (5–100 %), `genAutoStartChargeSoc` (0–100 %),
`genAutoExitChargeSoc` (5–100 %), `batteryMaxChargedCurrent` and
`batteryMaxDischargeCurrent` (0–55 A, model-dependent). Each field also accepts
its snake_case spelling as a fallback; mode codes outside 0/1/2/4 are passed
through unchanged instead of being dropped. The ranges are documentation for
the entity bounds, not validation of readings — readings pass through unchanged.

**Write direction (customer rules 2026-11-13, opt-in since then).**
`POST /openApi/cmd/deviceSetting` with
`{"deviceSn": "<sn>", "content": {<changed fields only>}}`. The API returns no
result; 30 s later the read endpoint decides whether the write arrived. The
API does not reject out-of-range values, so `controls.py` validates first
against `GET /openApi/cmd/deviceSetting/params?typeCode=…&subTypeCode=…`
(`rang`, cached for 1 h) and falls back to the documented ranges above. The
params body is confirmed by the vendor export (2026-11-09): a list of
`{fieldName, rang, unit, fieldType, …}` records; the number entities take their
slider bounds from it at setup. Before
every write the current setting is read: an already matching value is skipped
and consumes no write slot (customer answer 4.2). Only masters and stand-alone
devices are written, at most twice per minute and device (see
`docs/OPEN_API_QUESTIONS.md` §14 and §15). Writable are exactly the seven fields
above — no power/export limit, no time-of-use schedule, no alarm
acknowledgement. The customer repeated on 2026-11-13 that the real ranges are
model-dependent and must be read from that params endpoint **before sending**
("the endpoints will get the detail, every model different").

The list parsers (`parse_plants`, `parse_devices`) skip records without a stable
id (`plantId` / `deviceSn`) instead of inventing one.

### 1.4 Customer answers 2026-11-11 (real sample bodies)

The customer answered the follow-up questions of 2026-11-11 with real,
anonymised response bodies and short statements. Source: the customer's answer file
`Fsolar_HA_Open_Questions_2026-11-11_antworten.md`. These answers override the assumptions of §1.3
wherever they conflict; the `REAL_*_BODY` fixtures in `tests/test_open_api.py`
pin them (serial and plant id replaced, Chinese `alias` omitted).

**Superseded in part by §1.5** (second customer round, 2026-11-11): the status
codes, the `ratedPower` unit, the `ctPower` rule, the `emsSoc` cause and the
running-state question are answered there.

| Topic | Answer (2026-11-11) |
| --- | --- |
| Hybrid path | 2026-11-11: "the functions that the old scheme can achieve will be maintained in the old scheme" — **superseded on 2026-12-08**: the legacy endpoints are withdrawn, only `/openApi/**` may be used |
| Number format | Confirmed: watts, encoded as strings (`"pvPower": "5209"`); "no data" is `null` (the sample carries `"emsSoc": null`) |
| `deviceDataBasic.status` | The real body answers `"status": "NM"` — assumed to mean `normal` (mapped in `_DEVICE_STATUS_ALIASES`, documented as an assumption). Further abbreviations (AL, OF, …) are an open question in `OPEN_API_QUESTIONS.md`; they are not guessed. **Superseded by §1.5.** |
| `ratedPower` | `"ratedPower": "16"` for an IVGM16K — reads as kW, not W. Unit unconfirmed: the parser field was renamed to `rated_power` (no unit suffix), feeds no entity and no scaling is applied until the customer clarifies. **Superseded by §1.5: kWp.** |
| `gridPower` vs `ctPower` | `gridPower` measures the **grid port**, `ctPower` returns the CT value (customer, §4). Sign convention confirmed: positive = import, negative = export — for both. The sample shows opposite signs (`gridPower: "13340"`, `ctPower: "-13400"`), recorded without interpretation. `ctPower` is parsed into `DevicePower.ct_power_w` as the documented alternative for CT-metered devices; quirk 3 (`has50K`/`acTtlInPower`) stays solved over the legacy endpoints. **Superseded by §1.5: `ctPower` replaces a zero `gridPower`.** |
| `emsSoc` | Contradictory: the 0-placeholder problem exists ("YES"), but at the same time "use emsSoc, all models use emsSoc". Unresolved → `battery_soc` stays legacy-fed with the `emsSoc == 0 → battSoc` fallback (quirk 4); the question stays open. **Superseded by §1.5: a 0 means "no battery communication".** |
| Timestamp | 2026-11-11: `devicePowerData` has **no** device-level time field. **Resolved 2026-12-09:** `deviceDataHistory.dataList.deviceDataTime` (device local time) supplies `last_reported`; `dataList.workMode` supplies the running state |
| `meterPower` scope | "Each device is independent and does not distinguish between master and slave"; all devices report `meterPower`. The integration reads one device per config entry — no special case needed |
| `deviceRole` | `/openApi/devices/list` returns `deviceRole`: `0` stand-alone, `1` slave, `2` master (§7). Not part of the current poll; it is the future replacement for the legacy `mstSlv` marker in the device selection |
| Parameter ranges | Model-dependent, not hard limits: `GET /openApi/cmd/deviceSetting/params?typeCode=…&subTypeCode=…` returns `rang` (e.g. `"0~55"`), `fieldType` and `unit` per field. The write path consumes it: the ranges bound the `number` entities and validate every write, and `operatedMode.rang` supplies the mode labels |
| Running state | Still unanswered (the §3 answer pointed at `deviceSetting/params`, a different topic) — `work_mode` stays a legacy attribute. **This was answered in §1.5.** |

### 1.5 Customer answers 2026-11-11 (second round)

Source: `Fsolar_HA_Open_Questions_2026-11-11_v2_answers.md` plus the customer's
API doc export (`tmp/openApi_26-11-11.md`, apipost SPA download). These answers
close the §1.4 open points; where they contradict §1.4, they win.

| Topic | Answer (second round) | Consequence in the integration |
| --- | --- | --- |
| Running state (`workMode`) | "The Inverter only support operatedMode … We do not provide parameters to directly modify the value of workMode." No live running-state field exists in the Open API; `operatedMode` is the configured strategy and the only write value they support | `work_mode` stays a legacy attribute and is documented as a permanent legacy dependency for live data — not a migration gap |
| `emsSoc = 0` or empty | "…due to the inverter not establishing communication with the battery pack, and the user may have disconnected the connection between the inverter and the battery pack" | A `0` in `devicePowerData.emsSoc` cannot be told apart from a real 0 %. `battery_soc` stays legacy-fed with the `emsSoc == 0 → battSoc` preference; the raw Open API value stays visible as `open_battery_soc` |
| `status` codes | "FT: Fault, NM: Normal, AL: Alarm, OL: Offline, NR: inventory"; "NM means the device is online" | `_DEVICE_STATUS_ALIASES` maps all five codes; `OL` is **offline** (the previous `"ol" → normal` assumption was wrong and is fixed). `fault` is a fifth state the spec list does not name; `online` is derived as `True` for normal/alarm/fault, `False` for offline, `None` for inventory/unknown |
| `ratedPower` unit | `kWp` | Parser field renamed to `rated_power_kwp`; still feeds no entity (no unit conversion happens anywhere) |
| `ctPower` sign / zero case | Sign confirmed (+ import / - export). "gridPower be 0 and ctPower have value, ctPower will replace it" | `resolve_grid_power()` implements exactly that: `gridPower` when non-zero, `ctPower` when `gridPower` is `0` or missing. `grid_power` is therefore now Open-API-fed, and the resolved value also feeds the physical import/export channels behind the energy trackers; a hard Open API `0` never overrides a measured legacy grid value (the `acTtlInPower` case). The one sample with opposite signs stays documented as an installation-level anomaly |
| `plants/list`, `plantPowerData` | Sample bodies delivered (envelope with `dataList`, `total: null`; plant power with `emsSoc: "49.5"`) | Not wired in this increment; `parse_plants`/`parse_plant_power` already accept these shapes |
| `plantDataEnergy` / `deviceDataEnergy` | Sample bodies with `records`, `dataTime`, `timeStamp` (ms) and cumulative fields (`gridInput`, `feedOutput`, `batCharEnergy`, …) | Parameters: the period parameter is `type`, `total` is allowed, values are **per-period deltas**. No parser wired yet |
| `deviceDataHistory` | Sample body with 100+ fields, `dataTimeStr`/`deviceDataTime`, `workMode: "5"`, `acTtlInpower`, `ctPower`, `meterPower`, temperatures (`tempMax` = heat sink, `tempMin` = ambient) | Feeds the two temperature sensors; the sample confirms a device-level timestamp **does** exist on the history endpoint (unlike `devicePowerData`) |
| `deviceDataWarn` | Exists: `GET /openApi/data/deviceDataWarn/{deviceSn}?state=1` returns `warringName`, `warringType` (`F`/`W`), `warnCode`, `dataTimeStr`, `timeZone` | Not wired yet; the endpoint exists and the field is `warnCode`, not `failCode`. `F` = fault, `W` = warning |
| Time zone | Timestamps are in the plant's **local** time | Relevant once energy periods are wired |
| History parameters | `dateStr` format `yyyy-MM-dd HH:mm:ss`, page size max 300 | For a later history increment |
| Temperatures | Unit °C (the history sample carries `tempMax`/`tempMin` as °C) | For the temperature increment (telemetry item 6) |

### 1.6 Customer answers 2026-11-12 (API documentation + questions)

Source: the customer's reply to our six questions, inline in
`customer_message_openapi.md`, plus the vendor API export `openApi.md`
(update 2026-11-09). These answers close §1.2 and win over earlier documents.

| Topic | Answer | Consequence in the integration |
| --- | --- | --- |
| Units of the live endpoints | `plantPowerData`/`devicePowerData` are **watts for every model**. `deviceDataHistory` keeps the documented per-model split (T-REX kW, IVGM W) | Live parsers stay unscaled (W). History power values need a model-aware factor before they may be used |
| `gridPower` vs `ctPower` | `gridPower` while it is neither `null` nor `0`; otherwise `ctPower` when it is not `null` | `resolve_grid_power()` already implements exactly this. No sign flip — one sample with opposite signs stays an open anomaly |
| `devices/list` | `deviceRole` **is** returned (the doc sample was outdated). The real body also carries `plantName`, `timeZone`, `alias`, `deviceModel`, `deviceType`, `status`, `typeCode`, `subTypeCode` and the version fields | The richest per-device source; wiring is a separate increment (§Phase D) |
| Host for login and refresh | "`https://open-api.felicitysolar.com` is the real one" | Conflicts with the observed `401` on that host for data calls; the switch happens only after live verification with an enabled account |
| Login flow | 2026-11-03: "use the old" (two-step) — **superseded 2026-12-08**: `POST /userlogin` is withdrawn, login goes straight to `/openApi/sec/login` with the RSA-encrypted account password | `async_login()` is back to the v0.1.0 single step (2026-12-09); verified without credentials: encrypted password → `1002001`, plaintext → `10010027` |
| Account enablement | Open API access is enabled **per account** (separate key / app ID) | Operational: ask the customer to enable the test accounts before Open API features are verified live |
| Plant-level home load | `meterPower` is the home load on `plantPowerData` as well | `parse_plant_power` must read the load from `meterPower`, never the grid |
| Fault codes | Not needed: `deviceDataWarn` already returns `warringName` (readable), `warringType` (`F`/`W`), `warnCode`, `dataTimeStr`, `timeZone`; request params `startTime`/`endTime` (max 7 days) or `state` (0 unprocessed, 1 processed, 2 expired, 3 in progress) | No code table is required; the event text is shown verbatim |
| Hardware version | `devices/list` carries `hardwareVersion`; `deviceDataBasic` does not | Read it from `devices/list` |
| `workMode` | Numeric enum, T-REX `0` Power On … `5` Line Mode … `8` Turn Off | Label fallback when `workModeStr` is absent |
| `deviceSetting/{sn}` read | Requires the `Lang: en_US` header; answers with `code: 0` and a flat object | Send `Lang` on every `/openApi/**` call |
| `/openApi/**` identification | Some accounts answer `401` unless `X-User-Permission: HomeAssistant` is present (verified 2026-11-17) | Send the header on data, login and refresh calls |
| Node header | Since the node rollout of 2026-12 every request (including the login) sends `Node: INT` or `Node: EU`. The FSolar web bundle defines `rw = { INTERNATIONAL: "INT", EUROPE: "EU" }` and puts the value on every request; a client without it gets `{"code": 1006062, "message": "Due to an upgrade of the Fsolar server, please update your app to the latest version."}` for existing accounts (customer report 2026-12-07, v0.14.1) | `FelicityClientConfig.node` / `node_code()`; `FelicityClientUpgradeRequired` maps the code to `server_upgrade_required` |

**Field semantics (documented 2026-11-12).** The vendor's field table names the
values unambiguously; `meterPower` is **not** the grid value:

| Field | Meaning | Unit |
| --- | --- | --- |
| `meterPower` | Home load | T-REX kW / IVGM W in history; the device snapshot delivers whole-system totals in kW |
| `acTtlInpower` | Total grid power (negative = feed-in) | as above |
| `ctPower` | External CT power | as above |
| `acTotalOutActPower` | Backup load (active power) | as above |
| `emsPower` | Battery power | as above |
| `workMode` | Running state enum (0–8) | – |
| `devTempMax`/`devTempMin` | Not delivered by the T-REX (field table only) | °C |
| `tempMax`/`tempMin` | Inverter heat sink / ambient temperature (customer, 2026-11-19) | °C |

The energy flow (`/device/get_energy_flow2`) reports watts for every model; the
whole-system totals of `POST /device/get_device_snapshot` are kilowatts while
its per-phase fields are watts. `build_snapshot()` scales only the confirmed
totals (`_watts_from_flow_then_snapshot`).

**Known limitations of the hybrid merge.** The source of the grid channels can
switch between Open API and legacy from one poll to the next; each switch can
produce a one-off trapezoid step in the kWh counters, and while the Open API
reports a hard `0` that the legacy payload fills, the energy trackers keep
integrating the legacy value. `battery_soc` stays `unknown` when the legacy
payload reports no SOC, even if `devicePowerData.emsSoc` carries a value — the
legacy fallback is deliberate (see A2) until a model-independent way to tell a
real `0 %` from "no battery communication" exists.

---

## 2. Supported Installation Types (Phase 1)

- **Single inverter** — one inverter operating independently
- **Master-slave group** — one master inverter with one or more slave inverters, treated as one logical energy system

Supporting multiple independent master-slave groups in one HA setup is **out of scope for Phase 1**.

---

## 3. Required API Structure

### 3.1 Entity Hierarchy

```
Plant
└── Energy System (one per HA config entry)
    ├── Inverter A — master (or standalone)
    ├── Inverter B — slave
    └── Inverter C — slave
```

### 3.2 System-Level Live Readings

**Endpoint:** `GET /openApi/system/{systemId}/live`

Returns aggregated values for the complete energy system. For a master-slave group this is the **sum/aggregate** across all inverters — HA must not add individual device readings on top.

```json
{
  "systemId": "ESA-001",
  "plantId": "PA-001",
  "isAggregate": true,
  "timestamp": "2026-10-30T10:15:00Z",
  "readings": {
    "solarPowerW": 3200.0,
    "gridPowerW": -450.0,
    "batteryPowerW": 800.0,
    "batterySocPct": 72.0,
    "houseLoadW": 2950.0,
    "workMode": "Zero Export"
  },
  "dailyEnergy": {
    "solarKwh": 12.4,
    "gridImportKwh": 1.1,
    "gridExportKwh": 0.3,
    "batteryChargeKwh": 5.2,
    "batteryDischargeKwh": 4.8
  }
}
```

**Fields marked as REQUIRED by the HA integration:**

| Field | Required | Notes |
|---|---|---|
| `systemId` | ✅ | Stable ID, persists across sessions |
| `plantId` | ✅ | Used for grouping in HA |
| `isAggregate` | ✅ | `true` = master-slave, `false` = standalone |
| `timestamp` | ✅ | ISO 8601 UTC or epoch ms |
| `readings.solarPowerW` | ✅ | |
| `readings.gridPowerW` | ✅ | Sign: **positive = import**, negative = export |
| `readings.batteryPowerW` | ✅ | Sign: **positive = charging**, negative = discharging |
| `readings.batterySocPct` | ✅ | 0–100 |
| `readings.houseLoadW` | optional | |
| `readings.workMode` | optional | |
| `dailyEnergy.*` | optional | Required for HA Energy Dashboard |

**Missing/unavailable values must be `null`, never `0` or `"-"`.**  
A `0` is interpreted as "the inverter measured zero", not "no data".

### 3.3 Device List

**Endpoint:** `GET /openApi/system/{systemId}/devices`

```json
{
  "systemId": "ESA-001",
  "devices": [
    {
      "deviceSn": "IV-B1",
      "role": "master",
      "model": "IVGM-5K",
      "firmwareVersion": "1.2.3",
      "online": true
    },
    {
      "deviceSn": "IV-B2",
      "role": "slave",
      "model": "IVGM-5K",
      "firmwareVersion": "1.2.3",
      "online": true
    },
    {
      "deviceSn": "IV-B3",
      "role": "slave",
      "model": "IVGM-5K",
      "firmwareVersion": "1.2.2",
      "online": false
    }
  ]
}
```

**Required fields:**

| Field | Required | Notes |
|---|---|---|
| `deviceSn` | ✅ | |
| `role` | ✅ | `"master"`, `"slave"`, or `"standalone"` |
| `model` | ✅ | Used for HA device info |
| `online` | ✅ | Per-device — needed for partial disconnection detection |
| `firmwareVersion` | optional | Shown in HA device info |

### 3.4 Plant / System Discovery

**Endpoint:** `GET /openApi/plants`

```json
{
  "plants": [
    {
      "plantId": "PA-001",
      "plantName": "My Home",
      "systems": [
        { "systemId": "ESA-001", "systemName": "Energy System A" }
      ]
    }
  ]
}
```

This allows the HA config flow to let the user select their plant/system without entering IDs manually.

### 3.5 Controls

Control commands must explicitly declare their scope to avoid ambiguity in master-slave setups:

```json
// Request
POST /openApi/system/{systemId}/control
{
  "scope": "system",
  "parameter": "workMode",
  "value": "Self Use"
}

// Or per-device:
POST /openApi/system/{systemId}/control
{
  "scope": "device",
  "deviceSn": "IV-B1",
  "parameter": "socLimit",
  "value": 20
}

// Response
{
  "accepted": true,
  "parameter": "workMode",
  "value": "Self Use",
  "effectiveAt": "2026-10-30T10:16:00Z"
}
```

**Sending a command to the master must not automatically be assumed to control the whole group** unless `scope: "system"` is explicitly set.

---

## 4. Sign Conventions

| Measurement | Positive means | Negative means |
|---|---|---|
| `gridPowerW` | Import (buying from grid) | Export (selling to grid) |
| `batteryPowerW` | Charging | Discharging |
| `solarPowerW` | Always positive | — |
| `houseLoadW` | Always positive | — |

> If the existing API uses inverted signs for grid (positive = export), we can configure this via the `grid_power_sign` setting already in the integration — but the Open API should use the convention above as the default.

---

## 5. What the HA Integration Needs That Does Not Exist Yet

These capabilities require new cloud support and are **not currently available**:

| Capability | Priority | Notes |
|---|---|---|
| Stable `systemId` per energy system | High | Currently we resolve plant+device on every login |
| `role` field (master/slave/standalone) on each device | High | Phase 2 requirement |
| Explicit `null` for unavailable readings | High | Current API returns `0` or `"-"` |
| Daily cumulative energy totals at system level | Medium | Needed for Energy Dashboard |
| Plant/system discovery endpoint | Medium | Makes config flow user-friendly |
| Controls with explicit `scope` | Low | Phase 2 |

---

## 6. Standalone Inverter Example (full payload)

```json
{
  "systemId": "ESA-STANDALONE-001",
  "plantId": "PA-HOME",
  "isAggregate": false,
  "timestamp": "2026-10-30T10:15:00Z",
  "readings": {
    "solarPowerW": 1800.0,
    "gridPowerW": 200.0,
    "batteryPowerW": -500.0,
    "batterySocPct": 45.0,
    "houseLoadW": 1500.0,
    "workMode": "Self Use"
  },
  "dailyEnergy": {
    "solarKwh": 8.2,
    "gridImportKwh": 0.4,
    "gridExportKwh": 0.0,
    "batteryChargeKwh": 3.1,
    "batteryDischargeKwh": 2.7
  }
}
```

## 7. Master-Slave Group Example (full payload)

```json
{
  "systemId": "ESB-MASTER-001",
  "plantId": "PA-FARM",
  "isAggregate": true,
  "timestamp": "2026-10-30T10:15:00Z",
  "readings": {
    "solarPowerW": 9600.0,
    "gridPowerW": -1200.0,
    "batteryPowerW": 2400.0,
    "batterySocPct": 68.0,
    "houseLoadW": 6000.0,
    "workMode": "Zero Export"
  },
  "dailyEnergy": {
    "solarKwh": 37.5,
    "gridImportKwh": 0.0,
    "gridExportKwh": 2.1,
    "batteryChargeKwh": 15.6,
    "batteryDischargeKwh": 12.3
  }
}
```
