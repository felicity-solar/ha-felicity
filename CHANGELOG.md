# Changelog

All notable changes to this integration are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
versioning follows [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- **Native day and month energy counters.** Local TCP (IVGM8K) now reads the
  day and month energy registers (PV1–PV4 generation, battery 1 charge and
  discharge, grid import/export, Home Load) and exposes six additional month
  energy sensors alongside the six day energy sensors. Cloud and TCP now use
  the same twelve counters, persisted in `.storage` across restarts.
- **Energy counters on older Modbus firmware.** When an inverter refuses the
  day/month blocks but still serves the lifetime counters (`0x1195`–`0x11B0`),
  day and month deltas are derived from those counters with persisted
  baselines (last lifetime value before local midnight / first of the month).
  Cloud month counters sum the measured day totals of the current month.
- Debug logging for failed Open API requests (method, URL, redacted headers,
  params, body, status and response) so errors returned by Felicity can be
  reported with the exact request parameters.

### Changed

- Day and month energy entities now use `state_class: total` with `last_reset`
  at local midnight (day) or the first of the month (month) instead of
  `total_increasing`. Home Assistant's daily/monthly `change` statistics are
  therefore immune to missed 00:00 polls and multi-day outages. The automatic
  Energy dashboard binds the daily chart to the day counters and the monthly
  chart to the month counters, showing their `state` statistic (the counter
  value at the end of each day/month). When no native counters are available
  and the integration falls back to power integration, all twelve entities
  revert to `total_increasing` with no `last_reset`.
- The automatic Energy dashboard now renders the daily (7 days) and monthly
  (12 months) charts with the bundled `custom:felicity-energy-bar-card` instead
  of `statistics-graph`. The card reads the finished periods from the
  recorder's long-term `state` statistics and shows the live counter value for
  the current day/month immediately (the hourly statistics only appear shortly
  after the full hour); on the `total_increasing` fallback it uses the
  `change` statistic and derives the current period from the live total.
- All `/openApi/**` calls (login, refresh and data) now use the node's
  `open-api` host: `https://open-api.felicitysolar.com` (International) and
  `https://open-api-eu.felicitysolar.com` (Europe). Existing entries with a
  stored `shine-api` data host are switched automatically.
- Integration brand assets (`custom_components/felicity_energy/brand/`) now use
  the official Felicity Solar logo: the orange circular "F" emblem as `icon.png`
  and the full wordmark as `logo.png`. The previous house-and-battery artwork
  and its `icon.svg` source have been removed.

### Fixed

- **Daily and monthly energy charts stayed empty or showed wrong bars.** The
  `statistics-graph` cards requested the `change` statistic, which is derived
  from the accumulated `sum` of the `total` + `last_reset` entities: `sum`
  only starts at the first poll's value (the first day/month showed just the
  delta since setup), and a corrected counter value inside the same reset
  period produced huge negative sums. The daily and monthly charts now use the
  bundled `felicity-energy-bar-card`, which shows the live counter value for
  the current day/month and the long-term `state` statistic (the measured
  counter value at the end of each period) for the finished days/months, so the
  monthly chart is populated immediately instead of waiting for the first full
  hour.
- Use the day/month energy register addresses of the `HomeAssistant
  ModbusTCP协议 V1.1` sheet (2026-12-29): PV1/PV2/PV3 day counters at
  `0x11B1`/`0x11B6`/`0x11BB` (month `0x11B2`/`0x11B7`/`0x11BC`) and battery 1
  charge month at `0x11C8`/`0x11C9`. The previous `0x1181`/`0x1186`/`0x118B`
  and `0x11C9` addresses were refused or misread, so PV day showed `0` and the
  battery charge month was 1000× too large.
- Read the HomeLoad month register (`0x11F5`/`0x11F6`, u32) so the TCP monthly
  chart shows the device's real month counter instead of only summing day
  totals seen since the last restart. Some IVGM6K firmware returns a corrupt
  high word (`0x11F5=3208` -> 21,027,426.8 kWh; `0x11AF`/`0x11B0` ->
  93,404,065.9 kWh). Readings above the lifetime Home Load counter or
  100,000 kWh are rejected instead of being published; the tracker then falls
  back to summing the measured day totals (persisted across restarts).
- Probe the optional IVGM8K day/month energy register blocks once per device
  and drop any block refused by the inverter (Modbus exception code 2), so
  gateways/firmware that do not serve the optional registers no longer fail the
  whole Modbus poll with `IllegalDataAddressError`. Supported channels still
  use `total` + `last_reset`; channels with neither day/month registers nor a
  lifetime counter stay `unknown` instead of being replaced with integrated
  power or a `0` value.
- Register the custom setup dialog frontend assets during `async_setup` and at
  the first `user` config-flow step so the customized "Add integration" flow is
  available before any config entry has been set up; previously it only
  appeared after an entry loaded.
- Align `modbus-connection[tmodbus]==4.12.4` with Home Assistant's built-in
  `modbus` integration and drop the `modbus` dependency from `manifest.json`.
  This removes the repeated uninstall/reinstall cycle between `4.12.4` and
  `4.12.8` that blocked the setup dialog. Legacy YAML `modbus` hub
  compatibility is retained.
- Make the custom setup dialog work across Home Assistant versions (2025.12
  `<ha-dialog>`/mwc-dialog and 2026.10 `<ha-dialog>`/`<wa-dialog>`/native
  `<dialog>`): mount the overlay inside the flow dialog's shadow root, close
  the modal `<dialog>` only when one is present so the overlay is not inert,
  handle radio selection via label clicks, and avoid double-closing the native
  dialog.

## [0.20.0] - 2026-12-24

### Added

- **Local Modbus TCP support.** The setup flow now starts with a connection
  type (`Felicity Cloud` or `Local TCP`). Local TCP reads inverters directly
  over Modbus TCP using verified register profiles, supports multiple inverters
  merged into one plant, and adds plant/device subentries, a local controls
  write path with read-before-write and rate limiting, and dedicated
  `problem`/`alarm` sensors.
- Legacy YAML `modbus` hub compatibility is retained.

### Changed

- `iot_class` changed to `local_polling` for the hybrid cloud/Modbus
  integration.
- `binary_sensor.problem` migrated to `sensor.problem`; existing entity registry
  entries are migrated automatically.
- Dependencies include `modbus-connection[tmodbus]==4.12.4`.

## [0.19.1] - 2026-12-23

### Changed

- Migrated the repository to GitHub (`felicity-solar/ha-felicity`): GitHub
  Actions for CI, docs (GitHub Pages) and releases, HACS custom repository
  installation, and updated documentation/metadata links. Removed the internal
  Gitea PR/release environment infrastructure.

### Fixed

- **HACS installation:** the release ZIP now contains the integration files at
  the ZIP root instead of a `felicity_energy/` subfolder. HACS `zip_release`
  extracts the asset directly into `custom_components/felicity_energy/`, so the
  previous layout created `custom_components/felicity_energy/felicity_energy/`
  and the integration did not appear under "Add integration". Manual
  installation now extracts the ZIP contents into
  `custom_components/felicity_energy/`; EN/DE documentation updated.

## [0.19.0] - 2026-12-17

### Changed

- **Dashboard: removed the "Plant" tab.** Customer report 2026-12-17: the
  plant view showed wrong battery SOC and grid values because the `plant_*`
  summary sensors take grid power and SOC from the master. The dashboard now
  only has Overview, Energy and Diagnostics (plus optional Controls); the
  `plant_*` sensors remain as entities. Existing dashboards are overwritten on
  load. (#115)
- **Removed the aggregated "(all plants)" dashboard.** Customer report
  2026-12-17: the hub dashboard showed the values of the selected inverter
  (host) instead of the whole plant. Existing hub dashboards are deleted on
  load/reload; the setup question and the `aggregated_dashboard` option are
  gone. (#114)

### Fixed

- **"Add plant" button and menu entry had no label.** The customer could not
  find the + button (#116): in `config_subentries.plant` the keys
  `initiate_flow.user` and `entry_type` used by Home Assistant were missing, so
  only an unlabeled + icon appeared. Now "Add plant" / "Anlage hinzufügen" /
  "添加电站"; the "already configured" text points to Settings → Devices &
  Services → Felicity Energy. EN/DE docs updated.

## [0.18.1] - 2026-12-14

### Fixed

- **Energy counters showed only the master instead of the whole plant.**
  Customer report 2026-12-14 (plant "50Kw*12 canteen食堂", 12 inverters): HA
  showed the device's daily value (serial anonymized, 46.1 kWh PV today),
  while the plant produces 87.5 kWh. The six energy sensors now come from
  `plantDataEnergy` (sum of all inverters: `generateEnergy`, `gridInput`,
  `feedOutput`, `batCharEnergy`+`bat2ChartEnergy`, `batDisEnergy`+`batDis2Energy`,
  `gridTiedEnergy`), with `deviceDataEnergy` and power integration as fallback.
- New parser `parse_plant_day_energy` for the real plant record (both battery
  banks are summed, missing channels stay `None`).

### History note

Home Assistant statistics start on the day of setup — the recorder does not
know the days before. The monthly value in HA is therefore smaller than the
portal monthly value as long as the integration has not run for the whole
month.

## [0.18.0] - 2026-12-14

### Added

- **"Last fault" sensor (`last_fault`).** Customer feedback: after a fault, the
  history only said "Problem: 异常", without code and meaning. The new sensor
  shows the newest fault from `deviceDataWarn` as `"<code> · <name>"` (e.g.
  `45 · 逆变电压故障`) and carries `fault_code`, `fault_name`, `fault_type`
  (`F`/`W`), `fault_time` and `fault_count` as attributes. Because the **state**
  changes per fault, code and text end up in the recorder history and logbook;
  the `problem` binary sensor remains the quick yes/no indicator. Translated
  EN/DE/ZH.

### Changed

- `FelicitySnapshot.latest_fault` returns the newest `F` message of the response
  window (sorted by report time), regardless of the order of the API list.

## [0.17.1] - 2026-12-14

### Fixed

- **Plant with several stand-alone inverters was not offered.** The customer's
  plant "IVGM20KLP3G01＃2" has five inverters, all with `deviceRole 0` (no
  master). The selection discarded such plants as "ambiguous". Now the plant
  remains visible; for diagnostics the first serial-number entry is chosen
  deterministically and the other devices are named in the log.
- **"Already configured" came too late and talked about the inverter.** A second
  entry for the same account is now aborted right after login (the plant list
  is not even loaded) and the text says what to do: open the existing entry and
  add more plants via "+". EN/DE/ZH.

### Documentation

- `how-to/controls.md` (EN/DE): the device page writes immediately, the
  dashboard "Controls" card collects changes and sends them only on **Save**.

## [0.17.0] - 2026-12-11

### Changed

- **Login needs the Open API password.** Live test 2026-12-09: the same account
  gets `1002006` ("Wrong password") at `/openApi/sec/login` with the **account
  password**, and `200 Success` with the **`openApiPassword`**. Felicity
  confirmed this on 2026-12-10: the value is released per account by an
  administrator and communicated to the requester; the FSolar app password is
  not valid. The dialog therefore asks for exactly this one password; the
  explanation is in the docs, and the integration's "?" button now points there
  (`manifest.documentation`).
- **Device selection counts only inverters.** Real `devices/list` responses
  list battery packs (`deviceType: BP`) with the same `deviceRole` as the
  inverter (`INV`) — the plant would otherwise not have been offered. `"INV"`
  is now in `INVERTER_DEVICE_TYPES`.
- **Only the documented Open API.** Felicity withdrew the legacy endpoints
  `/device/**` and `/plant/**` ("Home Assistant can only use the API on this
  document"). The poll now consists of five `/openApi/**` calls:
  `devicePowerData` (power, house load, state of charge), `deviceDataBasic` and
  `deviceSetting` (diagnostics), `deviceDataHistory` (temperatures, **running
  state** and **report timestamp**) and `deviceDataWarn` (faults).
- **`work_mode` and `last_reported` come from `deviceDataHistory`.** The
  manufacturer confirmed on 2026-12-09 `dataList.workMode` (numeric enum,
  table `WORK_MODE_LABELS`) and `dataList.deviceDataTime` (device time).
- `battery_soc` is now directly `devicePowerData.emsSoc`; the earlier legacy
  preference `emsSoc == 0 → battSoc` is gone with the legacy payload.
- The plant/device list comes from `plants/list` and `devices/list`; the legacy
  fallback for device and plant selection is gone.

### Removed

- `build_snapshot()` (legacy parser), `_merge_open_api()`, device cache,
  battery enrichment via `/device/get_device_snapshot`, the legacy plant
  fallback and the associated constants.

## [0.16.0] - 2026-12-10

### Changed

- **Login via `POST /openApi/sec/login` (manufacturer requirement).** Felicity
  withdrew `POST /userlogin` on 2026-12-08 ("due to interface security
  concerns … roll back to the initial version"). The integration signs in
  again in **one** step: RSA-encrypted account password to
  `{open-api}/{openApi/sec/login}` of the selected node. Verified without an
  account: encrypted password → `1002001`, plaintext → `10010027`.
- **A single login dialog.** Node, authentication method and credentials are
  now in one form instead of two dialogs; in demo mode the credential fields
  remain optional.
- **"Select device" is skipped when there is exactly one plant.** If the account
  returns exactly one plant, it is selected automatically; with two or more the
  selection still appears. Without a plant the flow aborts with `no_plants`
  ("no device found") instead of "Unknown error". The same applies to "Add
  plant": if only one is left, it is created directly.
- New error texts EN/DE/ZH (`required`, new text for `no_plants`).

### Fixed

- `10010027` ("RSA ciphertext error") is reported as an API error with a hint in
  the log — this is a key/padding problem, never a wrong password.

## [0.15.0] - 2026-12-08

### Added

- **Server selection before login.** A dedicated step before the login asks for
  the Felicity Cloud node: **International** (default) or **Europe**. A dropdown
  in the login form changed the visible spacing between fields, so the
  selection lives in its own dialog. The node determines both hosts of the
  account — `shine-api(-eu)` for login step 1 and the legacy data,
  `open-api(-eu)` for token login and refresh. It is stored as `server` and
  included in the unique ID, so the same e-mail can be a separate account per
  node. Existing entries without `server` keep using the international hosts.
- On reauth/reconfigure the entry's node is kept; switching it would orphan the
  account's plants.
- Translated for EN/DE/ZH (`International`/`Europe`, ZH `国际站`/`欧洲站`).

### Fixed

- **Login against the Felicity node: `Node` header was missing.** The current
  FSolar web client sends `Node: INT` or `Node: EU` on every call; since the
  node rollout (2026-12) the cloud answers an **existing** account from a
  client without this header with `code 1006062` ("Due to an upgrade of the
  Fsolar server, please update your app to the latest version."). That looked
  like an invalid password. The integration now sends the header on login,
  refresh and all data calls, and reports the code as `server_upgrade_required`
  (dedicated `FelicityClientUpgradeRequired`) instead of claiming
  `invalid_auth`.
- **"Add plant" on a demo entry ended in HTTP 500.** The subentry flow queried
  the cloud with the demo entry's credentials and ran into an unhandled
  `FelicityAuthError` — visible in the UI as "Could not load the configuration
  flow" (also in 0.14.1). Demo entries now abort with `demo_not_supported`, and
  an unreachable account shows a form error (`cannot_connect`/`invalid_auth`)
  instead of a server error.

## [0.14.1] - 2026-11-23

### Fixed

- **Plant view grid value comes from the master.** The sum of the `gridPower`
  values of all inverters gave −6.2 kW (export), while the device imported
  +15.4 kW. A plant has one grid connection, so the master's `gridPower` is
  read (like `meterPower`), not summed.
- **Plant state of charge** falls back to the device SOC when the master
  returns no `emsSoc` (T-REX: `null`).

## [0.14.0] - 2026-11-23

### Added

- **Plant view.** Five new sensors (solar, grid, battery, house load, state of
  charge) on a separate device `<plant> (plant)`: the **sum of all inverters**
  of the plant. Grid is `gridPower` per the customer; house load comes from the
  master's grid meter (`meterPower`), not as a sum (otherwise the same meter
  would be counted multiple times). Updates every five minutes; a faulty device
  is skipped.
- **Own dashboard view "Plant"** with tiles, 24 h history and a note that the
  device page still shows only the selected inverter. Translated for EN/DE/ZH.

## [0.13.14] - 2026-11-23

### Added

- **Statistics of the transition period deleted.** Data epoch 6 discards the
  stored state once so that the curves from the summed counters (21–23 Nov)
  disappear; the counters start again with the daily value.
- **Chinese translation (zh-Hans).** Config flow, entity names, service/issue
  texts, dashboard labels and the controls card are available in Chinese. The
  texts are machine-generated and may be corrected; the source remains
  `strings.json` (English).

## [0.13.13] - 2026-11-23

### Fixed

- **Counters show the device's daily value.** The six kWh sensors now mirror
  exactly the daily value from `deviceDataEnergy` (one device, one day) instead
  of summing over days. The value rises during the day and jumps to ~0 at
  midnight; Home Assistant treats this as a counter reset (customer correction
  2026-11-23: "the last data of the day").

## [0.13.12] - 2026-11-21

### Fixed

- **Statistics deletion via the recorder API.** Home Assistant 2026.10 offers no
  `recorder.clear_statistics` service; the integration now uses
  `Recorder.async_clear_statistics`. Data epoch 5 repeats the reset once so the
  old curves actually disappear.

## [0.13.11] - 2026-11-21

### Changed

- **Clean cut for the counters.** After the battery correction, the six kWh
  sensors start again with the device's daily value (data epoch 4). The
  integration deletes the old **long-term statistics** of the six energy
  sensors once via the recorder so the wrong curves disappear from the Energy
  Dashboard. If the recorder is unavailable, nothing happens and the statistics
  can be reset manually.

## [0.13.10] - 2026-11-20

### Fixed

- **Battery fields without summing.** Battery charge now reads only
  `batCharEnergy`, battery discharge only `batDisEnergy`. `bat2ChartEnergy` and
  `batDis2Energy` can be `null` and are no longer added (customer correction
  2026-11-20).

## [0.13.9] - 2026-11-20

### Changed

- **Counters start with the device's daily value.** When switching to
  `deviceDataEnergy`, the stored state is discarded again (data epoch 3). The
  six counters start with the inverter's current daily value — the number the
  Fsolar app shows — and grow with each poll afterwards.

## [0.13.8] - 2026-11-20

### Changed

- **Energy counters from device daily values.** The six kWh sensors now follow
  `deviceDataEnergy` of the selected inverter (customer mapping 2026-11-20):
  solar = `generateEnergy`, grid import = `gridInput`, export = `feedOutput`,
  battery charge = `batCharEnergy` + `bat2ChartEnergy`, battery discharge =
  `batDisEnergy` + `batDis2Energy`, home consumption = `gridTiedEnergy`. The
  daily values are running totals; the integration adds the delta per poll and
  the new daily value at midnight so the counters rise monotonically.
- **The power integration remains the fallback** for accounts without Open API
  access or without an enabled energy endpoint.

## [0.13.7] - 2026-11-20

### Changed

- **Energy counters start at 0 once.** Up to 0.13.5 the six kWh sensors were fed
  from the plant sum, which reported up to 32 kW instead of the real 2.3 kW for
  the canteen plant. The stored sums are therefore several times too high. A
  new data epoch discards them on the first start after the update; from then
  on the counters integrate the device values. Long-term statistics already
  written remain in Home Assistant and can be reset there per entity.

## [0.13.6] - 2026-11-20

### Fixed

- **Live values belong to the selected device.** The card showed the plant sum
  from `plantPowerData` even though it carries the serial number of the selected
  inverter (customer, 2026-11-20). Example: solar 42,660 W on the device page
  while the device itself reports 1.2 kW. The coordinator now reads the device's
  `devicePowerData`; `plantPowerData` is no longer layered on top. Plant values
  get their own view.
- **Demo client** accepts `device_sn`/`plant_id` like the real client.

## [0.13.5] - 2026-11-20

### Changed

- **Controls card with sliders.** The six numeric values (SOC and current
  limits) are now shown as sliders with range and step from the entity
  attributes, including value display and unit. The operating mode remains a
  dropdown. "Save" still sends all changed fields in one request.
- **Read-back is checked.** After saving, the draft stays visible until the
  device reads back after 30 s; then it shows "Applied" or "Not applied:
  <fields>". Service errors additionally appear as an HA toast with the concrete
  cause.
- **Empty values are visible.** If the device reports `unknown` for a field, the
  card shows "unknown" and disables the slider instead of leaving an empty
  field.
- **Overview tiles in two columns** instead of four; on narrow displays
  (especially Firefox) names and values were cut off.
- **Queries in the plant's time zone.** `dateStr` for `deviceDataHistory`
  previously came from server time and was on the wrong day for plants outside
  that zone. The integration now reads `timeZone` from `devices/list` (e.g.
  `UTC+08:00`) and queries in the hardware's local time; the record timestamps
  are tagged with this zone.
- **Temperature sensors corrected.** `tempMax`/`tempMin` from
  `deviceDataHistory` are the inverter's heat sink and ambient temperature
  (customer confirmation 2026-11-19) — not the battery and not a min/max pair.
  The entities are now called `heat_sink_temp` and `ambient_temp` ("Heat sink
  temperature" / "Ambient temperature"); the misnamed
  `inverter_temp_*`/`battery_temp_*` are removed by config entry migration 5.
  The T-REX does not provide `devTempMax`/`devTempMin`, so they are no longer
  read.

## [0.13.4] - 2026-11-18

### Fixed

- **Energy store writes atomically.** After an unclean stop, the demo energy
  file was zero bytes long and Home Assistant reported storage corruption.
  `Store(..., atomic_writes=True)` prevents this; the real plant stores were
  intact.
- **Card registration serialized.** With parallel setup of several entries,
  multiple instances tried to register the same static route
  (`RuntimeError: route already registered`). A lock registers it once.
- **`services.yaml` added** so Home Assistant describes the new service
  `felicity_energy.set_settings` and no longer logs "Failed to load
  services.yaml".

## [0.13.3] - 2026-11-17

### Fixed

- **Contradictory SOC pairs are rejected before sending.** A generator start of
  99 % with a stop of 80 % (or the grid equivalent) made the device reply with
  the opaque cloud error "Failed to send command.". The controller now checks
  start < stop (using the current values for unchanged fields) and reports the
  concrete contradiction.

## [0.13.2] - 2026-11-17

### Fixed

- **Controls card showed "Configuration error".** Home Assistant 2026.10
  replaces `window.customElements` during boot with a scoped registry after the
  extra JS has loaded. The card now registers itself in every registry it sees.
  It also understands entity keys with and without prefix and rebuilds the rows
  once the entity states are loaded.
- **Card and dashboard speak the same language.** Title, note, buttons and field
  names now come from the dashboard configuration (not from the browser's live
  language), with field names without the device prefix; on narrow screens
  label and input are stacked.

## [0.13.1] - 2026-11-17

### Fixed

- **No write without a read current state.** If the current settings could not
  be read, the batch/single write was still sent — during verification this
  accidentally changed the mode of a real plant (reverted immediately). The
  write now aborts with `WriteRejected`. The card also shows "Saved" when the
  service response contains no `changed` list.

## [0.13.0] - 2026-11-17

### Changed

- **Controls are enabled by default** (customer decision). Turning them off in
  the options removes the entities; a missing option value means on.

### Added

- **Save button in the dashboard:** the custom card `felicity-controls-card`
  keeps changes locally and sends them only on clicking **Save**. The new
  service `felicity_energy.set_settings` sends all changed fields in **one**
  request (still at most two writes per minute and device), reads the current
  values first and reads back after 30 s. Card and texts are EN/DE.

## [0.12.2] - 2026-11-17

### Fixed

- **`X-User-Permission: HomeAssistant` is now sent on all `/openApi/**` calls**
  (data, login, token refresh). Without the header some accounts answer `401`
  even though they are enabled for the Open API — confirmed live on the test
  account: no plants before, three plants, devices, ranges, labels and live
  values after.

## [0.12.1] - 2026-11-17

### Fixed

- **Misleading `no_data` message during login.** If the plant list is empty,
  the flow now aborts with `no_plants` instead of polling a snapshot and showing
  "login successful, but no measurements" on the login form. Plant validation
  maps auth, connection and API errors back to their own keys; the text no
  longer refers to a "selected inverter" when none is selected yet.

## [0.12.0] - 2026-11-17

### Added

- **Dashboard texts follow the HA language.** Views, tiles, tables and notes are
  now generated in English or German depending on `hass.config.language`.
  Previously they were always German, even with an English HA interface.

## [0.11.3] - 2026-11-16

### Fixed

- **Temperature history is now fast.** The customer measured: the endpoint
  answers in under one second. The cause of the ~22 s was our request with
  `pageSize=300` (100+ fields per record). Only the newest record is loaded now
  (`pageSize=1`, ~0.2 s); the endpoint sorts newest first (verified live).

### Removed

- The `history_timeout` option and the dedicated history timeout are gone —
  they were only a workaround for the oversized query. All Open API calls use
  the global 20 s limit again.

## [0.11.2] - 2026-11-13

### Changed

- **Internal cleanup:** the session fallback for dashboards is removed; they are
  created exclusively via the Lovelace `DashboardsCollection`. No functional
  change compared to 0.11.1.

## [0.11.1] - 2026-11-13

### Fixed

- **Automatic dashboards now survive a restart.** They were previously only
  registered in the running process (`hass.data[lovelace]`) and missing from
  `.storage/lovelace_dashboards`; after a restart they were gone. They are now
  created/updated via the `DashboardsCollection` and also deleted there when the
  option is turned off (issue #67).

## [0.11.0] - 2026-11-13

### Added

- **Configurable timeout for the history request.** `deviceDataHistory` takes
  ~22 s measured for one day; the timeout is now configurable in the options
  (default **300 s**, minimum **25 s**, maximum 900 s). A slow history request
  no longer blocks the live values. Applies only to the history/temperature
  calls; all others remain at 20 s.

## [0.10.1] - 2026-11-13

### Fixed

- **History timeout blocked the whole poll.** `deviceDataHistory` takes ~22 s
  measured for one day with 100+ field records; the global 20 s limit made the
  entire poll fail and all entities `unavailable`. The diagnostics call now has
  60 s, the live values keep running normally.

## [0.10.0] - 2026-11-13

### Added

- **Opt-in controls (`enable_controls`, off by default):** a `select` for
  `operatedMode` and six `number` entities for grid/generator SOC limits and
  maximum charge/discharge current. The customer approved controls on
  2026-11-13 (test device: master, serial anonymized).
- The write path follows the customer rules: read first (an already set value is
  skipped without a POST), master/stand-alone only, at most two writes per
  minute and device, local range validation (limits from
  `deviceSetting/params`), only the changed field in `content` and a read-back
  after 30 s. The entity never shows an assumed value.
- `deviceSetting/params` is read; the body shape is confirmed by the vendor
  export (`fieldName` + `rang` per record). The slider limits of the `number`
  entities follow the model values; the documented ranges remain fallback.
- The demo instance accepts writes so the PR environment shows the entities
  without a real device.
- **Verified live (2026-11-13):** `gridAutoStartChargeSoc` 20 → 25 on a
  T-REX-50KHP3G01, read back after 35 s and set back to 20.
- **Device-dependent mode labels:** `operatedMode` has different meanings per
  model. The labels come primarily from `deviceSetting/params` (verified live on
  the T-REX-50KHP3G01); the confirmed profile in `families.py` (T-REX/IVGM) is
  the fallback. Without either, no `select` is created, but a repair issue
  `unknown_device_family` with model and serial number.
- **Controls view in the dashboard** and a how-to page "Enable controls"; the
  `select` shows German state labels.

### Changed

- **Rules corrected:** `AGENTS.md` and `DESIGN.md` no longer call the integration
  "read-only". Writing is explicitly opt-in and bound to the rules in
  `AGENTS.md` §3.6.

## [0.9.1] - 2026-11-13

### Added

- **Integration icon and logo** (`custom_components/felicity_energy/brand/`):
  house with solar roof, battery and the orange energy-flow arc, plus a
  vector source (`icon.svg`) and a wordmark (`logo.png`).
- **Explanation instead of a wall of "Unbekannt".** When the Open API
  diagnostics are missing, the dashboard's diagnostics view now shows a
  conditional note that names the most likely cause (the account is not enabled
  for the Felicity Open API, with the log line to look for) and says that the
  live and energy values keep running.

## [0.9.0] - 2026-11-12

### Changed

- **One config entry per account, one subentry per plant** (customer scope, contract §8).
  The setup asks which plants the account should read and creates one subentry
  each — nothing is connected automatically. A plant becomes its own energy
  system: power and SOC come from the plant aggregate (`plantPowerData`), the
  diagnostics from its master/stand-alone device (`deviceRole`, legacy `mstSlv`).
- One client per account (single token lifecycle), one coordinator per subentry;
  entities carry `unique_id = subentry_id_key` and their own device per plant.
- A second dashboard: the aggregated account dashboard (opt-in at setup, default
  on) with one card per plant and a shared power graph, next to the per-plant
  dashboard.
- Further plants can be added later through the subentry flow; already
  configured plants are not offered again.

### Removed

- **No migration.** There was no production installation, so the old
  per-inverter entries are not migrated — remove them and set the integration up
  again. `async_migrate_entry` is gone and the config-flow version is 4.

## [0.8.0] - 2026-11-12

### Added

- **Four diagnostic temperature sensors** from
  `GET /openApi/data/deviceDataHistory/{deviceSn}`: inverter max/min and battery
  pack max/min in °C. The newest record wins (ordered by `deviceDataTime`); a
  `200` without a record list leaves them `unknown`. The history's power values
  are model-dependent (T-REX kW, IVGM W) and stay unused.
- **Diagnostic sensors for firmware version and rated power** (`kWp`) from
  `deviceDataBasic`.
- The dashboard's diagnostics view and the sensor reference list all of them.
- `devices/list` parsing now covers `deviceRole` (0 stand-alone, 1 slave,
  2 master), `alias`, `plantName` and the version fields
  (`hardwareVersion`, `masterVersion`, `slaveVersion`, `commVersion`) from the
  customer sample of 2026-11-12 — preparation for the plant/role wiring, no
  entity yet.

### Changed

- The `/openApi/**` data host is one constant
  (`const.OPEN_API_DATA_BASE_URL`, currently `shine-api`). The customer named
  `open-api`; the switch is a one-liner once an enabled account verifies it.
- Poll budget: seven requests (two legacy + five Open API).

## [0.7.3] - 2026-11-12

### Added

- **Problem binary sensor for inverter faults.** It reads
  `GET /openApi/data/deviceDataWarn/{deviceSn}` (no `state` filter, default
  window of seven days) and reports a fault (`warringType: F`) as `on`;
  alarms (`W`) and an empty answer are `off`. The API has no "currently
  active" flag — the event times are in the `faults` attribute.
  The attributes carry `faults` (readable name from `warringName`, code, type,
  time) and `fault_count`. No fault-code table is needed — the endpoint already
  returns the text. When the endpoint is rejected (401/403/998, i.e. an account
  without Open API access) the sensor stays `unknown` instead of faking "no
  fault"; timeouts and 5xx still fail the poll.
- The dashboard overview shows the fault entity next to the live tiles; the
  sensor reference lists `problem`.

## [0.7.2] - 2026-11-12

### Fixed

- **Grid power came from the home load.** The customer confirmed the field
  semantics on 2026-11-12: `meterPower` is the **home load**, `acTtlInpower` the
  **total grid power** (negative = feed-in) and `ctPower` the external CT. The
  legacy mapping read `meterPower` as grid, so an IVGM system showed its 24.34 kW
  house load as "grid import" while the portal showed 0 W. Grid now comes from
  `acTtlInPower`, with the CT as the zero/missing fallback; a reported `0`
  without a CT stays `0`.
- `workMode` is a numeric enum; a numeric code without `workModeStr` is mapped to
  its label (5 = "Line Mode") instead of showing the bare number.

### Added

- **House-load power sensor** (`home_power`, W) from `meterPower`, falling back
  to the sum of `homeLoadPowerL1..3`. The dashboard overview shows it next to
  solar, battery, grid and SOC.
- `Lang: en_US` on every `/openApi/**` request — required by the vendor
  documentation.
- `parse_plant_power()` reads the home load from `meterPower` and the grid from
  `gridPower`/`ctPower` (the plant power endpoint is still not wired).

## [0.7.1] - 2026-11-11

### Fixed

- **A rejected login was reported as an "unexpected API error".** `POST
  /userlogin` answers HTTP 200 even for a wrong password or an unknown account,
  with the reason in `message`/`data` (`1002006 Wrong password`, `1002001 User
  does not exist`, `2002006 password: must not be null`; the last digit of the
  password code varies, `10020061` after repeated attempts). Because `data` is
  then a string instead of the credential object, the flow ended in
  `FelicityApiError` (`api_error`) — a typo looked like a broken integration.
  Those business codes now map to `invalid_auth`, and every rejected login is
  logged once with code and message (never with credentials), so the reason is
  visible in the Home Assistant log.
- **`null` values in the energy flow hid real measurements.** The flow payload
  carries its full key set and leaves most fields `null`, while the device
  snapshot holds the value. `_Lookup` stored those `null`s and shadowed the
  snapshot, so `last_reported`, `work_mode` and `emsSoc` were permanently
  `unknown`. Found by comparing the integration against the Felicity portal
  side by side.
- **Battery power of T-REX/EMS systems was 0 while the portal showed 0.4 kW.**
  Their per-battery channels arrive signed (`batteryCharging = -200`,
  `batteryDischarge = -200`), so `charge - discharge` cancelled out. The
  aggregate `emsPower` is now the primary source; the channel difference is
  only used while both channels are non-negative.
- **Battery enrichment averaged every pack of the account.** A two-plant
  account reported 61.5 % (mean of six packs) for a device whose own EMS
  reported 20 %. Only packs of the inverter's plant are used now.
- **Wrong unit for the whole-system totals of the device snapshot.** The
  portal labels `meterPower`, `ctPower`, `acTtlInPower` and `totalConsumPower`
  as kW while the per-phase fields beside them are watts (`meterPower`
  24.34 kW next to `meterPowerL1` 8030 W). The totals the integration uses are
  now scaled to watts; uncertain aliases stay unscaled rather than risk a
  factor of 1000, and per-phase values are never touched.
- **A zero or missing meter value yields to the external CT.** That is the
  rule the customer confirmed for the Open API (`gridPower` ← `ctPower`), and
  it matches the portal, which shows both. An inverter with a disconnected
  meter now reports the real grid value instead of `unknown`.
- **The diagnostics gauges showed "Entity is non-numeric".** On accounts
  without Open API access the six gauges sat on permanently `unknown` sensors.
  They now appear only once a value exists; the complete list below still
  shows every sensor.

## [0.7.0] - 2026-11-11

### Changed

- **The automatic dashboard is now a showcase of every sensor.** It has three
  views: *Overview* (tile cards for solar, battery, grid and SOC, a 24 h power
  and SOC history, plus the device attributes `work_mode`, `last_reported`,
  `source` and `device_sn`), *Energy* (all six kWh counters, 7-day and 12-month
  deltas, a 7-day power balance) and *Diagnostics* (device model, status,
  collector serial, operating-mode setting, the four SOC limits and both current
  limits as gauges and as a complete list). Missing values stay `unknown`; an
  account without Open API access keeps the live and energy values and only the
  diagnostics stay `unknown`.

## [0.6.1] - 2026-11-11

### Fixed

- **Setup failed with "credentials rejected" on accounts without Open API
  access.** The inverter list loads over the legacy endpoints, but the
  validation poll then hit `/openApi/**`, which answers HTTP 401/403 or
  `code: 998` for accounts that are not enabled for the Open API — the flow
  reported `invalid_auth`. A token rejection now degrades the affected
  endpoints to "unavailable" for the session: the legacy values keep feeding
  the entities, one warning per endpoint is logged and the diagnostic sensors
  stay `unknown`, instead of failing setup and every poll. Timeouts, 429 and
  5xx still fail the poll (`UpdateFailed`).

## [0.6.0] - 2026-11-11

### Added

- **Hybrid data path (customer decision 2026-11-11).** The Open API is the
  primary source for the covered live values: `solar_power`, `battery_power` and
  `grid_power` come from `devicePowerData` with a legacy fallback (a missing
  spec field keeps the legacy value, never an invented `0`). A zero `gridPower`
  yields to `ctPower` (customer-confirmed rule, `resolve_grid_power`); the
  resolved value also feeds the import/export channels behind the energy
  sensors, and a hard Open API `0` never overrides a measured legacy grid value.
  `battery_soc`, the `work_mode` attribute and the `last_reported` attribute
  stay on the legacy endpoints: a `0`/empty `emsSoc` means "no battery
  communication", and the live `devicePowerData` endpoint has neither a running
  state nor a device-level timestamp (the history endpoint has both). The raw
  spec SOC rides along as the `open_battery_soc` attribute. Any Open API
  failure fails the whole poll (`UpdateFailed`, all entities `unavailable`);
  legacy error handling is unchanged.
- **Ten read-only diagnostic sensors** (`entity_category: diagnostic`) from
  `deviceDataBasic`/`deviceSetting`: `collector_sn`, `device_status`,
  `device_model`, `operated_mode` (enum label from `OPERATED_MODE_LABELS`),
  the four grid/gen auto start/exit SOC limits and both battery current limits
  (0–55 A, model-dependent). Unknown `operatedMode` codes are shown verbatim and
  appended to the enum options; missing values are `unknown`, never `0`.
- **Open API parsers pinned by the real sample bodies of 2026-11-11**
  (mapping specification 2026-11-10): `devicePowerData` (PV power, signed
  battery/grid power, household load, `ctPower`), `deviceDataBasic`
  (`collectorSn`, `status`, `ratedPower`) and the read direction of
  `deviceSetting`. Numbers arrive as strings in watts, `null` means "no data";
  `ratedPower` is kWp, so the field is `rated_power_kwp` and feeds no entity.
  The write direction stays unused.
- **Status codes confirmed (2026-11-11):** `FT` fault, `NM` normal, `AL` alarm,
  `OL` offline, `NR` inventory. `OL` was previously read as *online* — fixed;
  `fault` is a fifth state the spec list does not name, and `online` is derived
  as `True` for normal/alarm/fault, `False` for offline, `None` for
  inventory/unknown.
- **Demo client** serves the three Open API records
  (`async_get_device_power/basic/setting`), so the PR environment shows the
  new sensors in demo mode.

## [0.5.0] – 2026-11-03

### Added

- **Inverter selection after login.** The setup flow lists the account's
  inverters and requires an explicit choice: stand-alone inverters and the
  master of a parallel system are offered, slaves are filtered out
  (`mstSlv`). The first device is never connected automatically.
- One config entry per inverter. The unique id is the account fingerprint plus
  the serial number, so two inverters of the same account can coexist. The
  migration rewrites existing ids to the account + serial scheme; entries that
  never stored a serial keep their current version, are rewritten to the
  account fingerprint, are asked for a device on the next reauth and get the
  new version on the start after that.
- Documentation page `reference/api-endpoints.md` (EN/DE): every cloud endpoint
  the integration calls, what it sends, which fields it reads and how far each one
  is implemented — split into "used today" and "prepared, not connected", with the
  host of each call and how many requests a poll costs. Linked from the overview
  pages and the README, and listed in the docs navigation as `API Endpoints` /
  `API-Endpunkte`.
- The orphaned draft `docs/ENERGY_DASHBOARD.md` is gone; the German energy
  dashboard page now lives at `docs/de/energy-dashboard.md`, the English one at
  `docs/energy-dashboard.md`.
- `docs/OPEN_API_CONTRACT.md` and `docs/DESIGN.md` no longer duplicate the
  implementation status of the Open API endpoints; they point to that page instead.
  `docs/OPEN_API_QUESTIONS.md` gained §9, which asks Felicity whether login and
  refresh should move from `open-api` to `shine-api`.
- The README and the German overview page now share the same German terminology
  ("Abfrage", "Anmeldewege", "Konto"), and their entity and option labels match
  `translations/de.json`. The sensor tables in the German docs use the German
  entity names, the English ones the English names.

### Fixed

- T-REX/EMS systems reported 0 % state of charge and 0 W grid power while the
  Felicity portal showed the real values: the integration read `battSoc` and the
  CT fields (both 0 on these models) instead of `emsSoc` and `acTtlInPower`.
- With "positive = export" the import/export channels used by the energy tracker
  were swapped, so grid statistics were inverted for those installs. The
  channels are now always physical; only the displayed sign follows the option.
- Renaming the device in Home Assistant changes the entity IDs, but the
  generated dashboard kept the old ones and showed "entity not found". The
  dashboard is now rewritten when an entity ID of the entry changes.

## [0.4.0] – 2026-11-03

### Changed

- The setup flow no longer asks for a device name and an area. Home Assistant
  shows its own "Name and assign" dialog right after the entry is created, so
  the extra step asked for the same input twice. The ineffective dashboard
  toggle was removed from setup; the option (enabled by default) stays in the
  options flow.
- Documentation now describes the e-mail/password login and the automatic token
  refresh; the removed token-paste mode is gone from the guides.
- One config entry per Felicity account. The old "two entries with the same
  credentials for a second inverter" workaround no longer works — a duplicate
  setup is recognised and aborted. Per-plant selection comes with the Open API
  redesign.
- Newly generated PR test-environment passwords carry the prefix
  `pr-<n>-ha-felicity-`, so they can be told apart from other projects. Existing
  password files are reused unchanged.

### Fixed

- Docs deploy (`docs.yml`) failed after the merge of #33: the Unraid host
  resolves `git.zarembo.de` to `::`, so `git pull` on earth hit the local nginx
  ("repository not found"). The workflow now ships the built site as a tarball
  over `scp`, swaps it in after a successful transfer, keeps the `pr-*` preview
  directories, serialises runs with a concurrency group and verifies the public
  URL over TLS.
- The Open API reports a stale token as HTTP 200 with code: 998 and
  message: "Authentication failed". That was mapped to a plain API error, so
  the entities went unavailable instead of starting the reauth flow. Code 998
  and the word "authentication" are now treated as auth failures.
- Token expiry was stored as milliseconds while the refresh logic compares
  seconds, so the proactive refresh never ran and the access token silently
  expired until the next 401 forced a reauth. The access-token expiry is
  normalised to seconds on login, on refresh and when reading existing entries.
- The entry title falls back to the account e-mail address instead of an empty
  device name.
- Setting up the same account twice created two entries: the uniqueness
  fingerprint contained the access token, which changes on every login. New
  setups and migrated `login` entries now use one scheme — a fingerprint of API
  base URL + e-mail address — while the resolved inverter serial is stored in
  `device_sn` and pins the entry to the device it was validated against — new
  setups do that, migration only rewrites the id and moves the dashboard option.
  Entries with the removed token/oauth2 mode keep working with their stored token
  and are converted to a login entry on the next reauth or reconfigure.
- `ruff check` and `ruff format --check` are clean again: `dashboard.py`,
  `config_flow.py` and `tests/test_config_flow.py` were reformatted, and the
  ambiguous Unicode minus sign in the dashboard labels was replaced.

### Added

- `scripts/check_repository.py` validates versions, HACS metadata and the
  translation files; it is shared by CI and the review job and covered by
  `tests/test_check_repository.py`.
- Open API model and parsers (`open_api.py`): plants, plant power, plant energy
  and devices, with alias-tolerant field lookup and no invented zeros. Client
  helpers `async_get_plants()`, `async_get_plant_power()`,
  `async_get_plant_energy()`, `async_get_plant_devices()` and
  `async_get_device_basic()` build on the transport layer. The payload shapes are
  **assumed** (`docs/OPEN_API_CONTRACT.md` §1.3) and the helpers are not wired
  into the coordinator, so no entity can show a guessed value; parser/client
  tests pin the behaviour.
- Shared parsing helpers moved to parsing.py so the cloud client and the Open
  API model use the same number/date rules.
- Open API transport: `FelicityApiClient.async_open_api_request()` calls the
  `/openApi/...` endpoints with the token from the two-step login, using the
  `Bearer <token>` header and the Open API base URL. Path constants for plants,
  plant power/energy, devices, device basic/energy/history and device settings
  are added. The parsers in `open_api.py` work against assumed payloads and are
  not connected to the coordinator, so no entity can show a guessed value.
- `docs/OPEN_API_QUESTIONS.md` collects the open questions for Felicity (field
  names, units, "no data" representation, pagination, rate limits).
- `sensor.*_home_energy`: cumulative household consumption in kWh, integrated
  from `solar + grid - battery` and exposed as `total_increasing` for the Energy
  Dashboard. Missing components pause the channel instead of producing zero.
- Reconfigure flow: the three-dot menu re-runs the login for an existing entry
  (same entry, same entities and history). Previously a fresh login was only
  possible after a failed poll, or by deleting and re-adding the integration.
- PR docs preview: `.gitea/workflows/pr-docs-environment.yml` builds the MkDocs
  site for every pull request that touches the docs and publishes it at
  `https://pr-<n>.ha-felicity.pages.speicherguru.de/`. The preview is removed
  when the PR is closed. Development hosts are served with the Zarembo Internal
  CA wildcard certificate instead of Let's Encrypt.

### Changed

- The PR review now runs its checks in a separate `verify` job without secrets
  and hands the results to the review job as an artifact. The metadata and
  translation validation moved to `scripts/check_repository.py`, shared by CI,
  the review job and the release workflow.
- The review job keeps the model key, so it has no shell: `bash`, `edit`,
  `webfetch` and `external_directory` are denied. The verification output
  originates from PR code and is treated as data, not as proof.

## [0.3.1] – 2026-11-02

### Added

- Auto-created Lovelace dashboard per config entry (`dashboard.py`). Entity IDs
  are resolved via the entity registry.
- Documentation site built with MkDocs Material (English default, German
  translation) under `docs/`, published to Gitea Pages.
- How-to guides for the dashboard and a reference page for error messages.
- Automated docs deployment (`.gitea/workflows/docs.yml`).
- Automated PR review bot running against the Gitea API
  (`.gitea/workflows/pr-review.yml`).

### Changed

- `device_sn` and `plant_id` removed from the options flow.
- Dashboard registration is deferred until Home Assistant has fully started.
- README reduced to a short overview; details live in the documentation site.
- Docs deployment and PR infrastructure now share one `PR_GITEA_TOKEN` and the
  `PR_DEPLOY_*` secrets instead of `GITHUB_TOKEN` and `EARTH_*`.

### Fixed

- Dashboard config is written on every setup, not only on first creation.
- Entity IDs are read from the registry instead of being guessed from slugs.

## [0.3.0] – 2026-10-31

### Added

- Email + password login via the Felicity Open API (two-step: `/userlogin` →
  `openApiPassword` → RSA-encrypt → `/openApi/sec/login`). No account password
  is stored; only the resulting access token and refresh token are persisted.
- Silent token refresh via `POST /openApi/sec/refreshToken`. The integration
  proactively refreshes the token 60 s before expiry without reloading the
  config entry or interrupting sensor updates.
- Live integration tests against the real Felicity Cloud API (`tests/live/`).
  Skipped automatically when credentials are not set.
- How-to guides in `docs/how-to/`: reauthentication, options, multi-account.
- Dashboard YAML templates in `docs/dashboards/`.
- Bug report issue template (`.gitea/ISSUE_TEMPLATE/bug_report.md`).
- Technical findings and Open API contract in `docs/`.

### Changed

- OAuth2 Authorization Code + PKCE auth mode removed. The Felicity Cloud does
  not publish an OAuth2 server; the mode was unused and misleading.
- All user-facing strings and HA configuration switched to English.
- Debug log lines no longer include raw HTTP response bodies (security).

### Fixed

- Config flow reauth path now correctly updates the stored token without
  reloading the config entry.

## [0.2.0] – 2026-10-25

### Added

- Five native energy sensors (`kWh`, `device_class: energy`,
  `state_class: total_increasing`):
  - Solar Energy
  - Grid Import Energy
  - Grid Export Energy
  - Battery Charge Energy
  - Battery Discharge Energy
- Persistent energy integration using the trapezoidal rule, stored in
  `.storage/felicity_energy.<entry_id>.energy` and restored after restarts.
- Energy Dashboard can select the sensors directly; template and Riemann
  helpers are no longer needed.
- Internal split of grid and battery power into physical import/export and
  charge/discharge channels.

### Changed

- Nine sensors instead of four: four power/SoC sensors and five energy sensors.
- `scripts/pr-infra` and the release ZIP still contain only the integration;
  the new sensors are part of the integration code.
- Test suite extended to 53 tests.

### Fixed

- Missing power readings or long poll gaps no longer produce invented energy;
  affected channels are paused or re-baselined.

## [0.1.2] – 2026-10-25

### Fixed

- Preview and release instances remain reachable after the Home Assistant
  2026.10 HTTP config auto-revert.
- Templates no longer include an `http:` block; `X-Forwarded-For` and
  `X-Real-IP` are cleared at nginx. Without promoted `trusted_proxies`
  configuration the header set by Traefik caused HTTP 400.

### Changed

- The release instance uses the Home Assistant default HTTP configuration;
  the public URL remains unchanged.

## [0.1.1] – 2026-10-25

### Added

- Permanent release instance at <https://ha-felicity.speicherguru.de/> in
  demo mode.
- Container `ha-felicity-release`, port `127.0.0.1:18600`, dedicated config
  volume at `/mnt/user/appdata/ha-felicity-release`.
- Traefik router for the apex domain; the existing wildcard router for
  `pr-<n>.ha-felicity...` is unchanged.
- `update-release.sh` including dedicated configuration and nginx templates.

### Changed

- The release workflow deploys and updates the permanent instance automatically
  on every `v*` tag and verifies the public URL.
- The provisioner accepts `HA_OWNER_NAME` for the release owner.

### Fixed

- The long-lived token of the release instance is correctly moved to
  `ha-token` via `HA_TOKEN_OUTPUT=/config/.release-long-lived-token` and
  reused on subsequent releases.

## [0.1.0] – 2026-10-25

### Added

- First preview release of the `felicity_energy` integration.
- Four sensors:
  - Solar Generation Power (`W`, `power`, `measurement`)
  - Battery State of Charge (`%`, `battery`, `measurement`)
  - Battery Charge/Discharge Power (`W`, `power`, `measurement`)
  - Grid Import/Export Power (`W`, `power`, `measurement`)
- `DataUpdateCoordinator` with a 60-second default interval and a configurable
  range of 30 to 900 seconds.
- Three authentication modes:
  - Demo (simulated, deterministic values)
  - Felicity Cloud token (passwordless, production)
  - OAuth2 Authorization Code + PKCE (custom provider/bridge)
- Re-auth flow for expired or revoked tokens.
- Options flow for polling interval, serial number, plant ID, and grid sign
  convention.
- Tolerant mapping of Felicity Cloud fields including `pvTotalPower`,
  `battSoc`, `batteryCharging`/`batteryDischarge`, `meterPower`,
  `workModeStr`, and `dataTimeStr`.
- Battery enrichment via separate `BP` devices when the inverter does not
  report SoC or battery power.
- Honest failure behaviour: missing individual values become `unknown`,
  cloud outages make all sensors `unavailable`; no zero values are invented.
- German and English translations.
- 43 automated tests (parsing, HTTP, auth, config flow, coordinator, entities,
  demo simulation).
- Ruff configuration and Linux CI via Gitea Actions.
- Per-PR test environment on earth including automatic onboarding, demo config
  entry, nginx vhost, and credential publishing in the PR body.
- Tag-driven release workflow with version check and `felicity_energy.zip` as
  a Gitea release asset.
- Documentation: README, design document, AGENTS guide.

### Known Limitations

- Felicity does not provide a public OAuth2 server; OAuth2 mode requires a
  custom compatible provider.
- The native token has no refresh mechanism; re-auth is required on expiry.
- No control or energy balance sensors yet.
- HACS custom repositories are primarily supported via GitHub; this repository
  is on Gitea.

[Unreleased]: https://github.com/felicity-solar/ha-felicity/compare/v0.20.0...main
[0.20.0]: https://github.com/felicity-solar/ha-felicity/compare/v0.19.1...v0.20.0
[0.19.1]: https://github.com/felicity-solar/ha-felicity/compare/v0.19.0...v0.19.1
[0.19.0]: https://github.com/felicity-solar/ha-felicity/releases/tag/v0.19.0
[0.9.1]: https://github.com/felicity-solar/ha-felicity/compare/v0.9.0...v0.9.1
[0.9.0]: https://github.com/felicity-solar/ha-felicity/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/felicity-solar/ha-felicity/compare/v0.7.3...v0.8.0
[0.7.3]: https://github.com/felicity-solar/ha-felicity/compare/v0.7.2...v0.7.3
[0.7.2]: https://github.com/felicity-solar/ha-felicity/compare/v0.7.1...v0.7.2
[0.7.1]: https://github.com/felicity-solar/ha-felicity/compare/v0.7.0...v0.7.1
[0.7.0]: https://github.com/felicity-solar/ha-felicity/compare/v0.6.1...v0.7.0
[0.6.1]: https://github.com/felicity-solar/ha-felicity/compare/v0.6.0...v0.6.1
[0.6.0]: https://github.com/felicity-solar/ha-felicity/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/felicity-solar/ha-felicity/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/felicity-solar/ha-felicity/compare/v0.3.1...v0.4.0
[0.2.0]: https://github.com/felicity-solar/ha-felicity/releases/tag/v0.2.0
[0.1.2]: https://github.com/felicity-solar/ha-felicity/releases/tag/v0.1.2
[0.1.1]: https://github.com/felicity-solar/ha-felicity/releases/tag/v0.1.1
[0.1.0]: https://github.com/felicity-solar/ha-felicity/releases/tag/v0.1.0
