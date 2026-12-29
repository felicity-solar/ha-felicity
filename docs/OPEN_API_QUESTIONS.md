# Open API — questions for Felicity Solar

Status: answered by Felicity on 2026-11-03 — see `OPEN_API_CONTRACT.md` §1.0
for the confirmed contract; the follow-up answers of 2026-11-11 are recorded in
`OPEN_API_CONTRACT.md` §1.4 and summarised in section 10 below. The remaining
open points are listed at the end.

Reference: Phase 1 Product Scope Confirmation V1.0 (3 November 2026) and
`OPEN_API_CONTRACT.md`. Items 1–4 of the additional telemetry list are
implemented or in progress; items 5 and 6 depend on the fields confirmed below.

---

## 1. Open API authentication (answered 2026-11-03, kept as history)

> **Answered:** `/openApi/**` is served by `shine-api` and expects
> `Authorization: Bearer_<token>`; the path constants are correct. The
> observations below are the state before that answer and are kept for context.
> The only remaining question is the host split in §9.
>
> **Superseded 2026-12-24:** the customer decided all `/openApi/**` calls use
> `open-api` (`https://open-api.felicitysolar.com` /
> `https://open-api-eu.felicitysolar.com`) — see §13 item 4.

We log in with e-mail and password exactly as described:

1. ~~`POST https://shine-api.felicitysolar.com/userlogin` → returns `openApiPassword`~~
   **Withdrawn by Felicity on 2026-12-08**, replaced by a direct
   `POST /openApi/sec/login` with the RSA-encrypted account password.
2. `POST https://open-api.felicitysolar.com/openApi/sec/login` (RSA-encrypted
   password) → returns the token pair

The resulting token works for the existing endpoints, but not for `/openApi/**`:

| Request | Result |
| --- | --- |
| `POST shine-api /device/list_device_all_type` with `Authorization: Bearer_<token>` | `200`, data returned |
| `GET open-api /openApi/plants/list` with `Authorization: Bearer <token>` | `401` (Spring gateway, empty message) |
| same, with `Authorization: Bearer_<token>` | `401` |
| same, with the bare token | `401` |
| same, without any `Authorization` header | `200 {"code":998,"message":"Authentication failed"}` |
| `POST /openApi/sec/refreshToken` with `{"refreshToken": …}` | `200 {"code":998,"message":"The token has expired, please log in again"}` |
| `GET /openApi/i-do-not-exist` | `404` (Spring) |

The endpoints themselves exist: unknown paths return `404`, and every path from
the customer's list returns the `998` envelope when no header is sent.

### Questions

1. Which credential does `/openApi/**` expect, and in which header?
2. Is it the token from `/openApi/sec/login`, or does the account need a
   separate Open API key / app ID that has to be enabled for Home Assistant?
3. Why does `/openApi/sec/refreshToken` report the refresh token as expired
   when it was issued the same day?
4. Most useful: one working example call for `plants/list` — full `curl`
   including headers, with the token redacted. That answers all three at once.

---

## 2. Response payloads

For each endpoint we need one real (anonymised) response body and the request
parameters:

1. `GET /openApi/plants/list`
2. `GET /openApi/data/plantPowerData/{plantId}`
3. `GET /openApi/data/plantDataEnergy`
4. `GET /openApi/devices/list`
5. `GET /openApi/data/deviceDataBasic/{deviceSn}`
6. `GET /openApi/data/deviceDataEnergy`
7. `GET /openApi/data/deviceDataHistory/{deviceSn}`

For every endpoint please confirm:

| Question | Why it matters |
| --- | --- |
| Complete example response body | Field names are parsed exactly as returned |
| Parameter names and value formats | `plantId`, `deviceSn`, `dateStr`, `pageNum`, `pageSize` |
| Units | W or kW, Wh or kWh, numbers encoded as strings? |
| How "no data" is expressed | `null`, `"-"`, `0` or missing — we must never show a fabricated `0` |
| Timestamp format and time zone | ISO 8601, epoch ms, or local time? |
| Pagination and list envelope | Where the array sits, `total`, page size limits |
| Error format and codes | Envelope plus HTTP status codes |
| Rate limit | Requests per minute per account or token |

The assumed shape our parsers currently use is documented in
`OPEN_API_CONTRACT.md` §1.3; those aliases are the only thing that changes once
the real bodies arrive.

---

## 3. Alerts and fault codes (telemetry item 5)

We would like to expose a "problem" binary sensor plus the fault code itself.
The legacy device list already contains `failCode`, `wkState` and `status`; we
need to know whether the Open API offers the same, and what the values mean.

1. Is there a fault field in `devices/list` or `deviceDataBasic/{deviceSn}`?
   Which name?
2. Code table `failCode` → readable message. Does `0` mean "no fault"?
3. Can several faults be active at the same time (bitmask, list), or is it
   always a single current code?
4. Are there severity levels (warning vs. fault), or only a code?
5. Does an active fault disappear after acknowledgement in the portal, or does
   it stay until the cause is fixed?

Even without the code table we can show the raw code; the table only enables
readable messages in Home Assistant.

---

## 4. Temperatures (telemetry item 6)

1. Which fields provide battery and inverter temperatures, and in which
   endpoint?
2. Unit — °C or tenths of °C?
3. Are there per-pack values or only an aggregate per device?

---

## 5. Plant data (portal parity)

Which of these are available through `/openApi/plants/list`, and under which
names?

- plant name, status (online / offline / error / uncontrolled), current PV power
- installed capacity (kWp) and plant ID
- owner and installation date are **not** required for Phase 1, but harmless

If a value is not part of `plants/list`: which endpoint provides it, and how
often may it be polled?

---

## 6. Device data

- serial number, model, type/subtype
- firmware **and hardware** version
- online state and last report time
- rated power
- current operating state/mode (read-only, distinct from a configurable strategy)
- current fault information (see section 3)

Which of these come from `deviceDataBasic/{deviceSn}`, which from
`devices/list`?

---

## 7. Energy values

1. Please confirm that `plantPowerData` and `plantDataEnergy` are already
   aggregated across the whole plant for master–slave installations — we will
   not add individual inverter readings on top.
2. Are `plantDataEnergy` values cumulative counters or deltas per period?
3. Which parameter selects day / month / year / custom range, and in which date
   format?
4. Is the time zone the plant's local time or UTC?

For `deviceDataHistory/{deviceSn}`: expected `dateStr` format, allowed
`pageNum`/`pageSize`, maximum time span per request, fixed or selectable
resolution?

---

## 8. Structure and dashboards

The integration uses one config entry per **account** with one **subentry per
plant**; the user selects which plants to connect (per the scope confirmation,
we do not connect all plants automatically). `plants/list` must therefore return
every plant of the account in one call, and `devices/list` must be filterable by
`plantId`.

Adding the account asks once whether to create the **aggregated** dashboard (all
plants). A dashboard per plant is opt-in later, from that plant's details — so a
plant needs a stable identifier that survives a rename.

---

## 9. Host split between login and data calls

The confirmed contract says `/openApi/**` is served by `shine-api`, and the
prepared data methods target `shine-api`. The two token endpoints are the
exception: the integration still calls
`open-api.felicitysolar.com/openApi/sec/login` and `/openApi/sec/refreshToken`,
which is where they have worked so far.

1. Are `sec/login` and `sec/refreshToken` permanently served by `open-api`, or
   are they reachable on `shine-api` as well?
2. If both hosts work, which one should be used long-term? We would like to run
   every `/openApi/**` call against a single host.

---

## 10. Follow-up 2026-11-11 (customer document)

Source: the customer's answer file
`Fsolar_HA_Open_Questions_2026-11-11_antworten.md`, answers marked `==…==` in
the file.
Full record with the sample bodies: `OPEN_API_CONTRACT.md` §1.4.

### Answered / resolved

| Question | Answer |
| --- | --- |
| 1 Sample bodies, three endpoints | Delivered: real `devicePowerData`, `deviceDataBasic` and `deviceSetting` read bodies; pinned as `REAL_*_BODY` fixtures in `tests/test_open_api.py` |
| 1 Units / "no data" | Watts, numbers as strings; "no data" is `null` (sample: `"emsSoc": null`) |
| 2 Timestamp | "These data are for the current time" — no device-level time field; `last_reported` stays legacy, HA's `last_updated` covers freshness |
| 4 `gridPower` vs `ctPower` | `gridPower` = grid port, `ctPower` = CT; sign convention confirmed (+ import / − export). `ctPower` parsed as `DevicePower.ct_power_w`, no entity yet |
| 6 `meterPower` scope | Every device reports `meterPower` independently; no master/slave special case (one device per entry) |
| 7 `deviceRole` | `/openApi/devices/list` returns `deviceRole`: `0` stand-alone, `1` slave, `2` master — future replacement for legacy `mstSlv`, not part of the current poll |
| Ranges (`deviceSetting/params`) | Model-dependent, delivered per field as `rang`/`fieldType`/`unit` (example body in the customer document) |
| Hybrid confirmation | "The functions that the old scheme can achieve will be maintained in the old scheme" — the hybrid path is explicitly confirmed |

### Still open

1. **Host split for login/refresh (section 9 above)** — unchanged. The
   account-level Open API access from section 12 is the second open point from
   section 1 (question 2: separate key/app ID per account).
2. **The `ctPower` sign in one sample.** The customer confirmed "+ import / −
   export" for both fields, yet the `devicePowerData` sample carries
   `gridPower: "13340"` with `ctPower: "-13400"`. The rule is implemented as
   answered (`ctPower` replaces a zero/missing `gridPower`, same sign) and the
   anomaly is recorded in `OPEN_API_CONTRACT.md` §1.5; if field data ever shows
   an inverted CT sign, that entry is the reference.
3. **A fault state implies a reachable device (assumption).** The customer
   confirmed "NM means the device is online" and listed `FT` as *fault*, but not
   whether a faulty device still counts as online. The integration derives
   `online = True` for `FT` (a fault usually requires a reporting device) —
   documented as an assumption in `open_api.py`; a short confirmation would
   settle it.

The remaining items of this section were answered in the second customer round
of 2026-11-11 — see section 11.

---

## 11. Second round 2026-11-11 (customer document v2)

Source: `Fsolar_HA_Open_Questions_2026-11-11_v2_answers.md` plus the customer's
API doc export (`tmp/openApi_26-11-11.md`). Full record:
`OPEN_API_CONTRACT.md` §1.5.

### Answered / resolved

| Question | Answer | Handled in the code |
| --- | --- | --- |
| A1 Running state | The Open API has no live `workMode` field; `operatedMode` is the configuration and the only supported value ("we do not provide parameters to directly modify the value of workMode") | `work_mode` stays a legacy attribute, documented as the remaining legacy dependency for live data |
| A2 `emsSoc = 0` | Caused by the inverter not communicating with the battery pack (or a disconnected battery) — not a placeholder bug | `battery_soc` stays legacy-fed with the `emsSoc == 0 → battSoc` preference; `open_battery_soc` keeps the raw value |
| A3 `status` codes | `FT` fault, `NM` normal, `AL` alarm, `OL` offline, `NR` inventory; "NM means the device is online" | All five map in `_DEVICE_STATUS_ALIASES`; `OL` is offline (fixed), `FT` is a separate `fault` state, `online` derived for normal/alarm/fault |
| B1 `ratedPower` unit | `kWp` | Field renamed to `rated_power_kwp`; still not exposed, so no unit error can reach a sensor |
| B2 `ctPower` | Sign confirmed (+ import / - export); "gridPower be 0 and ctPower have value, ctPower will replace it" | `resolve_grid_power()` applies the replacement; `grid_power` is now Open-API-fed |
| C1 Sample bodies | Delivered for `plants/list`, `plantPowerData`, `plantDataEnergy`, `devices/list`, `deviceDataEnergy`, `deviceDataHistory` | Parsers for plants/plant power already accept the shapes; energy/history remain unwired |
| C2 `deviceDataWarn` | Exists: `GET /openApi/data/deviceDataWarn/{deviceSn}?state=1`, fields `warringName`, `warringType` (`F`/`W`), `warnCode`, `dataTimeStr`, `timeZone` | Not wired yet — it is `warnCode`, not `failCode` |
| C3 `plantDataEnergy` parameters | Period parameter is `type`, `total` is allowed, values are per-period deltas | For the energy-statistics increment |
| C4 Time zone | Plant-local time | For energy periods |
| C5 History resolution | `dateStr` as `yyyy-MM-dd HH:mm:ss`, page size max 300 | For the history increment |
| C6 Temperatures | °C (history sample: `tempMax`/`tempMin`) | For the temperature increment |

---

## 12. Account-level Open API access

The `/openApi/**` endpoints reject the login token for some accounts
(HTTP 401/403 or `200 {"code": 998, "message": "Authentication failed"}`) while
the legacy endpoints accept the same token. This shows up when adding the
integration: the inverter list loads (legacy), then the validation poll fails
on the first Open API call.

Since 0.6.1 the client treats such a rejection as "this account is not enabled
for the Open API": the affected endpoints stay unavailable for the session, the
legacy values keep feeding the entities, and one warning per endpoint is logged.
Timeouts, 429 and 5xx still fail the poll.

**Open question for Felicity (section 1, question 2, still unanswered):** does an
account need a separate Open API key / app ID that has to be enabled, or is the
`/openApi/**` access tied to the account type (installer/owner/sub-account)?
A per-account enablement would explain why the same code works for some
accounts and not for others.

**Answered 2026-11-12:** access is enabled **per account** (separate key / app
ID). Operational consequence: the test accounts have to be enabled before any
Open API feature can be verified live. See section 13.

---

## 13. Answers 2026-11-12 and what remains open

Source: the customer's inline reply to the six questions of 2026-11-12 plus the
vendor API export `openApi.md`. The full record with consequences lives in
`OPEN_API_CONTRACT.md` §1.6.

### Closed

| Section | Question | Answer |
|---|---|---|
| §3 | Fault-code table, severity, bitmask | Not needed — `deviceDataWarn` already returns `warringName` as readable text next to `warringType` (`F`/`W`), `warnCode`, `dataTimeStr` and `timeZone` |
| §4 | Temperature fields/unit | `devTempMax`/`devTempMin` (inverter) and `tempMax`/`tempMin` (pack), °C, from `deviceDataHistory` |
| §6 | Hardware version | `devices/list` carries `hardwareVersion` (not `deviceDataBasic`) |
| §7 | Units of the energy endpoints | Values are per-period deltas (2026-11-11); the live power endpoints are watts for every model |
| §8 | Structure | Still an integration-side decision, not a vendor question |
| §9 | Host for login/refresh | "`open-api.felicitysolar.com` is the real one" — the token calls already run there; the *data* calls on that host answer `401`, so the switch is still open (see below) |
| §1 (Q2) | Login flow | "use the old" — the two-step flow stays supported |
| §12 | Account enablement | Per account (key/app ID), confirmed |

### Still open

1. `ctPower` and `gridPower` carry opposite signs in one T-REX sample
   (`gridPower 13340`, `ctPower -13400`). The precedence rule is now clear
   (`gridPower` unless `0`/`null`, then `ctPower`), the sign anomaly is not.
2. `state` semantics of `deviceDataWarn`: the doc lists 0 unprocessed, 1
   processed, 2 expired, 3 in progress, but the response sample contains no
   `state` field. Which filter returns the *currently active* events?
3. `deviceDataHistory` units are model-dependent (T-REX kW, IVGM W) while the
   live endpoints are W. Confirmation is only needed if history power values are
   ever used; temperatures are °C in both.
4. Host for data calls: the documentation says every API lives on
   `open-api.felicitysolar.com` (and the customer repeated that on 2026-11-12),
   the confirmed answer of 2026-11-03 said `shine-api` for `/openApi/**`, and in
   practice `open-api` returned `401` for data calls. **Resolved 2026-12-24:**
   the customer confirmed all `/openApi/**` calls use
   `https://open-api.felicitysolar.com` (International) and
   `https://open-api-eu.felicitysolar.com` (Europe).

---

## 14. Write test device and write rules (2026-11-13)

The customer named a test plant ("产品部IVGM20KLP3G1…", two IVGM20KLP3G1) and
marked its **master** (`<master-serial>`) as the device that may receive
commands. The slave (`<slave-serial>`) must not be written. Confirm the test
in the WeChat group before the first real write.

Read via `GET /openApi/cmd/deviceSetting/<master-serial>` (verified, `code 200`).
Write path verified live on 2026-11-13 on the customer's test account
(T-REX-50KHP3G01): `gridAutoStartChargeSoc` 20 → 25 was visible after 35 s and
was reverted to 20 the same way. No restart, no interruption.
Note `batteryMaxDischargeCurrent` reports `"224"` there, far outside the
documented 0–55 A: the limits are model-dependent and must come from
`GET /openApi/cmd/deviceSetting/params?typeCode=&subTypeCode=`, never hard-coded.

Rules confirmed by the customer:

1. Send only the fields that changed (`content`).
2. Read before writing; at most **two writes per minute** per device.
3. A write is asynchronous and returns no result: read back after **30 s**; an
   unchanged value means the write failed.
4. The API does **not** reject out-of-range values — validate them ourselves.
5. Only masters/stand-alone devices are writable, never slaves.

### Implementation (2026-11-13)

The write path is implemented as an opt-in (`enable_controls`, off by default):

- `select` for `operatedMode` plus six `number` entities (grid/gen start and
  exit SoC, maximum charge/discharge current),
- role guard via `devices/list` (only `deviceRole` 2 and 0),
- two writes per minute and device,
- validation before the POST, read-back after 30 s,
- the demo instance accepts writes for the PR environment.

**Open:** The shape of the `deviceSetting/params` body is still not confirmed.
The parser accepts a list of records with `field`/`fieldName`/`name` and `rang`
(`"0~55"`) as well as an object keyed by field name. If the response is missing
or unreadable, the documented ranges apply. Once a real body is available: add
the fixture and align the parser with it.

---

## 15. Answers 2026-11-13 (phase 2 "Controls" questions)

Source: `phase2_questions_2026-11-13.md`, answers inline by the customer.
These answers confirm the write path; where they repeat §14, §14 stays valid.

| Section | Question | Answer | Consequence |
| --- | --- | --- | --- |
| 1.1 | Endpoint and body | `POST /openApi/cmd/deviceSetting` (sample on `shine-api`), body `{"deviceSn": "<sn>", "content": {…}}` | Matches `async_write_device_setting`; no serial in the path |
| 1.2 | All or changed fields | "only send parameters you changed" | One field per request; the others stay untouched |
| 1.3 | Success/rejection | Asynchronous, no result; an out-of-range value produces **no error** — the device simply keeps its value | Local validation before the POST is mandatory |
| 1.4 | Read-back delay | 30 s; "if the value does not change, it can be determined that the write operation has failed" | `WRITE_READ_BACK_SECONDS = 30` |
| 2 | Writable parameters | Only the table: `operatedMode`, the four SOC limits, both current limits. No power/export limit, no time-of-use schedule | Exactly the seven implemented entities |
| 2.1 | Are `params` ranges binding? | "Yes binding for writes", but the API does not reject outside `rang` | `controls.py` validates against `params`, documented ranges as fallback |
| 2.2 | Anything we must not write? | The table parameters are allowed | No extra local blacklist |
| 3.1–3.3 | Parallel system | Slaves do not support writes; "you need limit it"; only one device per request | Master/stand-alone guard stays |
| 4.1 | Write rate | No account lock, "up to two times a minute at most" | `WRITE_LIMIT_PER_WINDOW = 2` |
| 4.2 | Concurrent portal change | "Read first, write later will overwrite the previous ones" | Read before every write; a no-op is skipped and consumes no slot |
| 4.3 | Restart/interruption | The provided parameters only change rules, no restart or interruption | No warning dialog needed |
| 5.1–5.2 | Write permission | Test machines are for testing and may be written freely; confirm in the WeChat group first | First real write only after that confirmation |
| 5.3 | Extra permission | "all the devices you can query, you can write" | The existing token suffices; the slave rule still applies |
| 6.1 | `state` filter | `state=0` returns unprocessed alarms, but the response has no `state` field | Already used for the problem sensor |
| 6.2 | Acknowledge events | Not supported for Home Assistant | No write for alarms |
| 6.3 | Repeated events | Possible; one acknowledgement would be enough — none exists | Unchanged |
| 7 | Login | Keep the current two-step login; `X-User-Permission` is only an identifier | No change |

**Confirmed (vendor API export `openApi.md`, update 2026-11-09):** the params
endpoint answers a flat list of field records:

```json
{"code": 200, "message": "Success", "data": [
  {"fieldName": "fpOverFrequencyDeratingEnd", "definition": "UF_transition frequency",
   "rang": "40~70", "unit": "HZ", "required": false, "fieldType": "Number",
   "description": "F(P) Over Frequency Derating End"}]}
```

`parse_setting_params()` reads exactly this shape (`fieldName` + `rang`); the
fixture `REAL_SETTING_PARAMS_BODY` in `tests/test_open_api.py` pins it. The
number entities take their slider bounds from these ranges at setup and fall
back to the documented ranges when the endpoint answers 404 ("No data") or not
at all.

**Model-dependent `operatedMode` (open):** the export carries per-family
attachments. T-REX/IVGM names `0 Selling Mode, 1 Zero Export To Load,
2 Zero Export To CT, 3 Scheduling Mode`; the IVEM/IVBM/IVPM/… attachment names
`0 General, 1 Backup, 2 Eco, 3 Gen`; the generic write body table names
`0 General, 1 Backup, 2 Eco`. **Live answer (2026-11-13):** `GET /openApi/cmd/deviceSetting/params` for a
T-REX-50KHP3G01 (`typeCode 82`, `subTypeCode 12898`) returns
`operatedMode.rang = "0:Selling First 1:Zero Export To Grid Port
2:Zero Export To CT 4:Selling First To CT"` — exactly the customer's mapping.
The parser turns that into codes and labels, so the device itself is the
primary label source; per-model guessing is no longer needed. `families.py`
(T-REX/IVGM) is only the fallback when the params answer is missing. Without
either, the select stays absent and the repair issue `unknown_device_family`
reports model and serial.

---

## 16. Question to the customer 2026-11-13 (model-dependent `operatedMode`)

**Status: answered 2026-11-13 (screenshot of the mapping specification).** The
customer's guidance: *"The real range of the parameter will return by api
`/openApi/cmd/deviceSetting/params?typeCode=&subTypeCode=`"* and *"the endpoints
will get the detail, every model different, please get the detail before
sending"*. Consequence: ranges **and** mode labels are read per device/model
before they are used; the documented ranges are only the fallback when the
endpoint has no answer. Implemented in
`controls.DeviceWriteController.async_get_settings()` and covered by the live
T-REX check (219 ranges, labels `0 Selling First … 4 Selling First To CT`).

We are about to expose the working-mode setting in Home Assistant. Your API
export `openApi.md` shows different `operatedMode` mappings:

| Source | Codes |
| --- | --- |
| Attachment T-REX / IVGM | `0` Selling, `1` Zero Export To Load, `2` Zero Export To CT, `3` Scheduling |
| Attachment IVEM / IVBM / IVPM / IVCM / IVAM / IVPS / IVPA | `0` General, `1` Backup, `2` Eco, `3` Gen |
| Generic write body | `0` General, `1` Backup, `2` Eco |

Your mapping specification of 2026-11-10 names `0` Selling First,
`1` Zero Export To Grid Port, `2` Zero Export To CT, `4` Selling First To CT.

1. Which mapping is authoritative for the IVGM20KLP3G1 test devices?
2. Which code set applies to each model family, and how do we reliably
   identify the family — `deviceModel` prefix, `typeCode`/`subTypeCode`, or
   something else?
3. Are there other settings whose **meaning** (not just the range) differs by
   model?
4. For which families may we expose the mode control at all?

Until the answer arrives, only T-REX/IVGM gets the mode select; every other
model produces the repair issue `unknown_device_family` with model and serial.

---

## 17. `X-User-Permission` header (2026-11-17)

The customer noted that the Postman export sets `X-User-Permission:
HomeAssistant`. The integration did not send it. Live check against the
customer's other test account:

- without the header: `/openApi/plants/list` → `401` (the legacy endpoints work)
- with the header: the same call returns three plants, six devices with
  `deviceRole`, 219 setting ranges, mode labels and live values

The answer in §15 ("only an identifier") was therefore incomplete. The client
now sends the header on every `/openApi/**` call, including login and token
refresh.
