# API endpoints

This page lists every cloud endpoint the integration uses or is prepared to use,
what it sends and which fields it reads, together with its current implementation
status. It is the single source of truth for the status; the contract itself
(confirmed answers from Felicity, assumed payload shapes) lives in
[`OPEN_API_CONTRACT.md`](../OPEN_API_CONTRACT.md), open points in
[`OPEN_API_QUESTIONS.md`](../OPEN_API_QUESTIONS.md). English is the source page;
`docs/de/reference/api-endpoints.md` must be kept in sync.

| Status | Meaning |
| --- | --- |
| **used** | Called by the running integration today: the data calls feed entities, login and refresh handle the token. |
| **parser + tests** | Normalising parser in `open_api.py`, covered by tests against assumed payloads — the shapes follow the mapping specification of 2026-11-10; the real bodies of the wired endpoints are pinned in `OPEN_API_CONTRACT.md` §1.4. Not wired into the coordinator. |
| **not started** | The path constant exists, but there is no parser, no client method and nothing calls it. |
| **not implemented** | Named by Felicity, but no constant, parser or call exists. |

All endpoints return the same envelope:

```json
{"code": 200, "message": "success", "data": {...}}
```

`code: 998` arrives with HTTP 200 and means "not authenticated". On `/openApi/**`
it marks the account as not enabled for that endpoint: the call degrades for the
session instead of triggering a reauth loop (expiry is handled by the refresh
path, which raises `FelicityAuthError` → reauth). Numbers arrive as strings,
"no data" is `null`, and timestamps are the local time of the plant. Every
`/openApi/**` request sends `Authorization: Bearer_<token>`, `Lang: en_US` and
`X-User-Permission: HomeAssistant`.

Every request — login included — also sends `Node: INT` or `Node: EU`, the
node of the entry. The current FSolar web client sets it in the same place
(``rw = { INTERNATIONAL: "INT", EUROPE: "EU" }`` in its bundle), and since the
node rollout of 2026-12 the cloud refuses an existing account from a client
without it:

```json
{"code": 1006062,
 "message": "Due to an upgrade of the Fsolar server, please update your app to the latest version.",
 "data": "..."}
```

The integration raises `FelicityClientUpgradeRequired` for that code and shows
the `server_upgrade_required` error instead of claiming the password was wrong
(`invalid_auth`), because the credentials were never the problem.

---

## Hosts

Felicity serves the API from two nodes. The config flow asks for the node before
the credentials and stores it as `server`:

| Node (`server`) | Login / refresh and `/openApi/**` data calls | Legacy host |
| --- | --- | --- |
| `international` (default) — `SERVER_INTERNATIONAL` | `open-api.felicitysolar.com` — `OPEN_API_BASE_URL` | `shine-api.felicitysolar.com` — `DEFAULT_API_BASE_URL` |
| `europe` — `SERVER_EUROPE` | `open-api-eu.felicitysolar.com` — `EU_OPEN_API_BASE_URL` | `shine-api-eu.felicitysolar.com` — `EU_API_BASE_URL` |

The node is chosen per account (the same e-mail can hold one account per node)
and is part of the entry's unique id. Existing entries without a `server` keep
the International hosts, because `resolve_server()` falls back to it.

| Host | Used for |
| --- | --- |
| Open API host — `open_api_base_url` | all `/openApi/**` calls: `POST /openApi/sec/login`, `POST /openApi/sec/refreshToken` and every `/openApi/data/**`, `/openApi/devices/**`, `/openApi/plants/**` data call (stored as `open_api_data_base_url`) |
| legacy host — `api_base_url` | retired `/device/**` and `/plant/**` endpoints; kept only for backwards compatibility |

Since 2026-12-24 (customer decision) every `/openApi/**` call uses the node's
`open-api` host for both International and Europe. Since 2026-12-08 this is the
only allowed API: Felicity withdrew the legacy `/device/**` and `/plant/**`
endpoints ("Home Assistant can only use the API on this document").

---

## Used today

Login, token refresh, `devicePowerData`, `deviceDataBasic`, `deviceSetting`,
`deviceDataWarn`, `deviceDataHistory` (temperatures, running state and report
timestamp), `plants/list`, `devices/list`, `plantPowerData` and
`plantDataEnergy`. All of these calls, including login and token refresh, run
on the node's `open-api` host.

### `POST /openApi/sec/login` — login (`open-api`)

Body: `{"userName": "<e-mail>", "password": "<RSA-encrypted account password>"}`.
The password is encrypted with Felicity's public key (RSA, PKCS#1 v1.5) and is
never stored or logged. Returns `token` (already prefixed `Bearer_`),
`refreshToken`, `tokenExpireTime`, `refTokenExpireTime`. Both expiry values are
normalised to seconds; both tokens are stored in the config entry.

A rejected login also answers with HTTP 200, but with a business code and the
reason in `message`/`data` (observed 2026-11-11, confirmed 2026-12-09):

| Code | `message` | Meaning |
| --- | --- | --- |
| `10010027` | `RSA ciphertext error` | the password could not be decrypted — key or padding changed, never a wrong password |
| `1002001` | `User does not exist` | unknown account |
| `1002006` / `10020061` | `Wrong password` | wrong password (the last digit varies) |
| `2002006` | `password: must not be null` | missing credentials |
| `1006062` | `Due to an upgrade of the Fsolar server …` | client generation refused (`server_upgrade_required`) |

The credential codes are mapped to `invalid_auth` — they describe the submitted
data, not a broken API. Any other non-success code stays `api_error`, and every
rejected login is logged once with code and message (never with credentials).

### `POST /openApi/sec/refreshToken` — token refresh (`open-api`)

Body: `{"refreshToken": "<token>"}`. Returns a new pair; the old tokens are
replaced and persisted. A reauthentication starts when

- the HTTP status is 401/403, or
- the response has no `data` block, or
- the response carries no new `token`.

HTTP 429, 5xx and timeouts are API/connection errors: the sensors go
`unavailable` and the next poll tries again. A `code: 998` answer is a different
case — HTTP 200 carrying an auth code is treated as a failed login, raises
`FelicityAuthError` and starts the reauth flow.

### `GET /openApi/data/devicePowerData/{deviceSn}` — power values

The live source for the whole snapshot: `pvPower` (solar), `emsPower` (battery,
positive = charging), `gridPower` (grid, + import / - export) and `meterPower`
(home load). Customer answer of 2026-11-11 (B2): when `gridPower` is `0` or
missing while `ctPower` carries a value, the CT reading replaces it —
implemented in `resolve_grid_power()`. The resolved value also feeds the
physical import/export channels behind the energy trackers. `emsSoc` is the
state of charge; it is reported as measured, so a `0` is shown as `0 %`.

### `GET /openApi/data/deviceDataBasic/{deviceSn}` — device info

Feeds the diagnostic sensors `collector_sn`, `device_status` and
`device_model`. The customer confirmed the status codes on 2026-11-11:
`FT` fault, `NM` normal, `AL` alarm, `OL` offline, `NR` inventory — all five
map in `_DEVICE_STATUS_ALIASES` (the full words of the spec work as well).

### `GET /openApi/cmd/deviceSetting/{deviceSn}` — read settings

Feeds the diagnostic sensors `operated_mode` (enum label from
`OPERATED_MODE_LABELS`), the four SOC limits and the two current limits. The
real read body is a flat object with numeric values. Only the GET direction is
read; nothing is written.

**If the account is not enabled for one endpoint** — `/openApi/**` answers HTTP
401/403 or `code: 998` — that call is unavailable for the session: the live
values keep updating from `devicePowerData`, the integration logs one warning
per endpoint, and the affected diagnostic sensors stay `unknown`. Timeouts, 429
and 5xx still fail the poll. If `devicePowerData` itself is rejected, the poll
reports "no data" instead of starting a reauth loop.

### `GET /openApi/data/deviceDataWarn/{deviceSn}` — faults and alarms

Feeds the `problem` binary sensor. No `state` filter is sent: the customer's
`0` means "unprocessed", not "currently active", and filtering could make a
processed but still active fault disappear. Without the filter the endpoint
answers with its default window of seven days. Optional in the API:
`startTime`/`endTime` (`yyyy-MM-dd HH:mm:ss`, together, at most seven days) and
`state` (`0` unprocessed, `1` processed, `2` expired, `3` in progress).
Fields read: `warringName` (readable text), `warringType` (`F` fault / `W`
alarm), `warnCode`, `dataTimeStr`, `timeZone`, `deviceSn`. No fault-code table
is needed. The sensor reports a fault when the answer contains an `F` event;
the event times are in the `faults` attribute. The API has **no** "currently
active" flag (open question in `OPEN_API_QUESTIONS.md` §13). When the endpoint
is rejected (401/403/998) the sensor stays `unknown` — it never reports "no
fault" for an account it could not read.

### `GET /openApi/data/deviceDataHistory/{deviceSn}` — temperatures

Feeds the four diagnostic temperature sensors. Request: `dateStr` (local now),
`pageNum=1`, `pageSize=1`; the endpoint sorts newest first (verified live on
2026-11-16, confirmed by the customer), so the single record is the newest one.
`dateStr` is the plant's **local** time (customer, 2026-11-20), taken from
`devices/list.timeZone` (e.g. `UTC+08:00`) and read once at setup. The record
timestamps are plant-local as well and are pinned to that zone.

Loading 300 records took ~9 s, one record ~0.2 s. Fields read: `tempMax`/
`tempMin` (heat sink / ambient of the inverter, confirmed 2026-11-19), all
°C. `devTempMax`/`devTempMin` are not part of the T-REX payload. The
history's power values are model-dependent (T-REX kW, IVGM W) and stay unused;
a `200` without a record list leaves the sensors `unknown`.

### Running state and report timestamp

Both come from `deviceDataHistory` — the vendor confirmed on 2026-12-09 that
`dataList.workMode` is the live running state and `dataList.deviceDataTime` the
device-local time of the report. `workMode` is a numeric enum (T-REX 0-8, IVGM
0-6, shared meaning) that `open_api.WORK_MODE_LABELS` turns into a label; an
unknown code stays `unknown` instead of becoming a made-up label.

---

## Open API — partially connected

`plants/list`, `plantPowerData` and `devices/list` feed the plant selection,
the plant pages and the time-zone lookup; `plantDataEnergy` feeds the six energy
sensors (see "Energy counters" below).

### Parser + tests

| Endpoint | Request | Primary fields |
| --- | --- | --- |
| `GET /openApi/plants/list` | no parameters | `plantId`, `plantName`, `status`, `capacity` (kWp), owner, installation date, PV power |
| `GET /openApi/data/plantPowerData/{plantId}` | – | `pvPower`, `gridPower`, `batteryPower`, `batterySoc`, `loadPower`, `dataTime` — plant-level aggregate |
| `GET /openApi/data/plantDataEnergy` | `plantId`, `timeDimension` (`day`/`month`), `dateStr` (`<yyyy-mm-dd> 00:00:00`) | PV today/month/year/total, grid import/export today, battery charge/discharge today — per period |
| `GET /openApi/devices/list` | `plantId` | `deviceSn`, `deviceModel`, `typeCode`, `subTypeCode`, `moduleVersion`, `online`, `ratedPower` in kWp, `deviceRole` (0 stand-alone, 1 slave, 2 master) |

The connected endpoints are documented in "Used today" above; their parser rows
live there.

The alias and fallback chains behind these names are documented in
`OPEN_API_CONTRACT.md` §1.3 and in `open_api.py`; household-consumption *energy*
is not among the parsed fields yet (the live `loadPower` of `plantPowerData` and
the `meterPower` of `devicePowerData` are).

The field names and ranges come from the Data Point & Cloud API Mapping
Specification of 2026-11-10, confirmed for the three connected endpoints by the
real sample bodies of 2026-11-11 (`OPEN_API_CONTRACT.md` §1.4). The second
customer round of 2026-11-11 settled the `plantDataEnergy` parameters: the
period parameter is `type`, `total` is allowed and the values are **per-period
deltas**, not cumulative counters (`OPEN_API_CONTRACT.md` §1.5).

### Energy counters

`GET /openApi/data/plantDataEnergy` (plant-wide, `plantId`, `timeDimension=day`,
`dateStr=<yyyy-mm-dd> 00:00:00`) feeds the six energy sensors; the record's
`generateEnergy`, `gridInput`, `feedOutput`, `batCharEnergy`+`bat2ChartEnergy`,
`batDisEnergy`+`batDis2Energy` and `gridTiedEnergy` map to solar, grid
import/export, battery charge/discharge and home consumption. When the plant
record is empty, `GET /openApi/data/deviceDataEnergy` (same shape for the
selected inverter) is used, then the local power integration.

`GET /openApi/cmd/deviceSetting/params` and `POST /openApi/cmd/deviceSetting`
are used by the opt-in write path (`enable_controls`, off by default); see
`DESIGN.md` §7.5. The params call supplies the per-model ranges and the
`operatedMode` labels; the write sends only the changed field with
`deviceSn` in the body.

### Nothing unimplemented

Every endpoint Felicity named is now either in use or backed by a parser.

---

## Rate limits and polling

- 300 requests per minute per account.
- One poll costs five requests: `devicePowerData`, `deviceDataBasic`,
  `deviceSetting`, `deviceDataWarn` and `deviceDataHistory`.
- The plant time zone is read once per plant from `devices/list` and cached.
- The plant totals poll every inverter's `devicePowerData` and runs on its own
  300 s interval.
- The token is refreshed proactively 60 s before it expires, so the refresh is a
  rare extra request rather than a per-poll cost.

The numbers come from `const.py` (`PLANT_TOTALS_INTERVAL = 300`,
`DEFAULT_SCAN_INTERVAL = 60`); the 300 requests per minute are from the confirmed
contract. At the default 60 s interval that is about five requests per minute
plus the plant-totals poll every five minutes — far below the limit.

---

## Rules the parsers follow

1. A missing field stays `None` and becomes `unknown`, never `0`.
2. Unit-suffixed strings (`"3.2 kW"`) are rejected while the units are
   unconfirmed; a wrong unit is worse than no value.
3. Sign conventions are normalised in one place: battery positive = charging,
   grid positive = import (configurable for display).
4. A failed poll makes **all** sensors `unavailable`; there is no stale value.
