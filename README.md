<p align="center">
  <img src="custom_components/felicity_energy/brand/icon.png" alt="Felicity Solar" width="96">
</p>

# Felicity Energy for Home Assistant

Custom integration for **Felicity Solar** hybrid inverters and batteries.
It reads live values from the Felicity Cloud or directly over local Modbus TCP
and provides main, diagnostic, `problem` and `alarm` sensors. On by default —
switchable in the options — it writes device settings (operating mode, SOC and
current limits) to a master or stand-alone inverter.

Every value comes from the documented Open API (`/openApi/**`) on the node the
account lives on: the power values (including grid power with the `ctPower`
replacement) from `devicePowerData`, the diagnostics from `deviceDataBasic` and
`deviceSetting`, faults from `deviceDataWarn`, and the running state plus the
report timestamp from `deviceDataHistory`. Felicity withdrew the legacy
`/device/**` endpoints on 2026-12-08 ("Home Assistant can only use the API on
this document").

**Documentation:** <https://felicity-solar.github.io/ha-felicity/>

**Repository:** <https://github.com/felicity-solar/ha-felicity>

---

## Data sources

The integration supports two data sources, selected in the setup flow:

- **Felicity Cloud** — sign in with the Open API password issued for your
  account. One config entry per account, one plant subentry per plant.
- **Local TCP** — enter each inverter's IP address, port, Modbus unit (1 by
  default) and plant name directly in the dialog; the integration owns the
  connection (one socket per `host:port`), so **no YAML `modbus` hub is
  needed**. Devices that share a plant name are merged into one plant. The
  register profile is matched from the model the device reports; only verified
  profiles are offered. Missing measurements stay `unknown` (never `0`).
  Writes use the same guards as the cloud path (read-before-write, verified
  role, two writes/minute/device, profile ranges, read-back). Cloud remains
  fully supported; the manifest's `local_polling` IoT class is a compromise
  for the hybrid integration.

The `set_settings` service targets a device with `device_key` (Modbus) or
`plant_id` (cloud). Modbus entries require `device_key`; cloud entries keep
their existing `plant_id` behaviour.

The verified-profile registry currently contains `ivgm8k_v1` (see
[`docs/MODBUS_REGISTER_MAP.md`](docs/MODBUS_REGISTER_MAP.md)). A model that
matches no verified profile (or several) reports `modbus_profile_unmatched`
instead of guessing a register layout; if the registry is empty the local TCP
dialog aborts with `no_verified_profiles`.

See `docs/MODBUS_DESIGN.md` and `docs/MODBUS_REGISTER_MAP.md` for details.

---

## Sensors

| Sensor | Unit | Device Class | State Class |
| --- | --- | --- | --- |
| Solar generation power | `W` | `power` | `measurement` |
| Battery state of charge | `%` | `battery` | `measurement` |
| Battery charge/discharge power | `W` | `power` | `measurement` |
| Grid import/export power | `W` | `power` | `measurement` |
| House load | `W` | `power` | `measurement` |
| Solar energy | `kWh` | `energy` | `total` / `total_increasing` |
| Grid import energy | `kWh` | `energy` | `total` / `total_increasing` |
| Grid export energy | `kWh` | `energy` | `total` / `total_increasing` |
| Battery charge energy | `kWh` | `energy` | `total` / `total_increasing` |
| Battery discharge energy | `kWh` | `energy` | `total` / `total_increasing` |
| Home consumption energy | `kWh` | `energy` | `total` / `total_increasing` |

The house load is the device-reported home load (`meterPower`); grid power
comes from `acTtlInpower`, with the external CT as the fallback.

Day and month energy counters use the device-reported registers whenever the
profile declares them (`total` with a daily/monthly `last_reset`); when no
native counter is available, the six totals are integrated from power and
persisted as `total_increasing`. They can be used directly in the Energy
Dashboard. For cloud-only installations, home consumption is the balance
`PV + grid − battery`; local Modbus reads the Home Load counter directly.

The names in the table are the translated entity names (without the device name
Home Assistant prepends when displaying them).

A **Last fault** sensor shows the newest event from `deviceDataWarn` as
`"<code> · <name>"` with the code, name, type, time and count as attributes, so
the recorder history keeps the fault text.

In addition, the Open API provides ten read-only **diagnostic sensors**
(`entity_category: diagnostic`): collector serial number, device status,
device model, operating mode (ENUM), four SOC limits and two current limits —
details in [`docs/reference/sensors.md`](docs/reference/sensors.md).

---

## Controls (on by default)

Controls are **enabled by default** and can be switched off in the options. They
then create one `select` and six `number` entities per plant:

| Entity | Effect |
| --- | --- |
| `select.…_betriebsmodus` | `operatedMode`: Selling First, Zero Export To Grid Port, Zero Export To CT, Selling First To CT |
| `number.…_netzladung_start_soc` | Grid charging start SOC (%) |
| `number.…_netzladung_stopp_soc` | Grid charging stop SOC (%) |
| `number.…_generator_start_soc` | Generator start SOC (%) |
| `number.…_generator_stopp_soc` | Generator stop SOC (%) |
| `number.…_maximaler_ladestrom` | Maximum charge current (A) |
| `number.…_maximaler_entladestrom` | Maximum discharge current (A) |

The dashboard offers the **Controls** view for this: change values, then press
**Save**. All changed fields are sent in **one** request. Local TCP devices use
the same card and rules; a plant with several inverters gets one Controls view
per writable device, each targeting its `device_key`.

The integration follows the rules confirmed by the customer:

- only **masters** and **stand-alone** devices; slaves and unknown roles are
  rejected,
- **read first, write later**: if the value is already set, nothing is sent and
  no write quota is consumed,
- at most **two writes per minute** per device,
- validation **before** sending: the slider limits come from
  `deviceSetting/params` (model-dependent); if the answer is empty, the
  documented ranges apply. The cloud API does not check them itself,
- **only the changed field** is sent,
- the API returns no result: the value is read back after **30 seconds**. If it
  stayed the same, the write failed; the entity keeps showing the value the
  device actually reports and never an assumed one.

The device itself supplies the mode labels (`deviceSetting/params`). If it does
not answer, the confirmed profile for T-REX/IVGM applies; without either, the
`select` is omitted and a notice with model and serial number appears under
**Settings → Repairs**, so the profile can be added. The number entities remain
available. For local TCP the verified register profile supplies the ranges and
mode labels; IVGM8K uses the single-unit `standalone` role because its protocol
document has no role register.

Control commands to a master affect the entire master-slave group.

---

## Features

- **Polling** via the HA `DataUpdateCoordinator` (default 60 s, configurable
  30–900 s).
- **Cloud login or local Modbus TCP** — no account password is stored:
  - **Felicity Cloud** — sign in with your Felicity Cloud e-mail address and
    password. The login runs over TLS and the second step additionally
    RSA-encrypts the derived secret; only the resulting access and refresh
    tokens are stored, never the password.
  - **Local TCP** — read inverters directly over Modbus TCP without a YAML hub.
  - **Demo** — deterministic simulation for compatibility/provisioning; it is
    not offered in the setup dialog and never activates automatically.
- **Automatic dashboard** — when setting up an account, a Lovelace dashboard is
  created in the sidebar (one per account, enabled by default, switchable in
  the options).
- **No invented zero values.** If a measurement is missing, the sensor becomes
  `unknown`. If the poll fails, **all** sensors become `unavailable` — never
  `0 W` or `0 %`.
- **Reauth flow** when the token can no longer be refreshed, plus
  **Reconfigure** in the three-dot menu to sign in again at any time.
- **Multi-account:** Multiple config entries can run simultaneously, each with
  its own sensor set and its own dashboard.

---

## Installation

### HACS (recommended)

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=felicity-solar&repository=ha-felicity&category=integration)

1. In HACS → **Integrations** → **Custom repositories**, add
   `https://github.com/felicity-solar/ha-felicity` with category **Integration**.
2. Install **Felicity Energy** and restart Home Assistant.
3. **Settings → Devices & Services → Add Integration → "Felicity Energy"**.

Releases provide `felicity_energy.zip` (`hacs.json` has `zip_release: true`), so
HACS installs the published release assets. The ZIP contains the integration
files at its root, which is the layout HACS extracts into
`custom_components/felicity_energy/`.

### Manual

1. Download the release ZIP `felicity_energy.zip` from
   [Releases](https://github.com/felicity-solar/ha-felicity/releases).
2. Create the folder `<HA config>/custom_components/felicity_energy/` and
   extract the ZIP contents into it, so that this path exists:

   ```
   <HA config>/custom_components/felicity_energy/manifest.json
   ```

3. Restart Home Assistant.
4. **Settings → Devices & Services → Add Integration → "Felicity Energy"**.

### Development from repository

```bash
git clone https://github.com/felicity-solar/ha-felicity.git
```

Copy `custom_components/felicity_energy` into your HA config directory and
restart Home Assistant.

---

## Setup

Setup asks for the **connection type** (**Felicity Cloud** or **Local TCP**)
first. The cloud credentials follow in a second dialog, so only the fields of
the chosen path are shown: **Server**, **login method**, e-mail address and
password. Demo entries (simulated values, no credentials) are created by the
preview provisioning automation, not through the setup dialog — and demo mode
**never** activates automatically when the cloud connection fails.

### Felicity Cloud account (production)

1. Add integration → **Connection type: Felicity Cloud** → **Submit**. The
   login dialog then asks for:
   - **Server**: the cloud node your account is registered on —
     **International** (default: `open-api.felicitysolar.com`) or **Europe**
     (`open-api-eu.felicitysolar.com`).
   - **Login method**: sign-in with e-mail and password.
   - **E-mail address** and **Password** (`https://shine.felicitysolar.com`),
     plus the **Open API password** Felicity issues for the account — the
     FSolar app password is rejected by the API (see
     [`docs/how-to/setup.md`](docs/how-to/setup.md#which-password-do-you-need)).
2. The integration logs in against `POST /openApi/sec/login` (one step) and
   stores only the resulting access and refresh tokens.
3. **Select plants** follows — and is skipped when the account has exactly one
   plant, which is then taken automatically. A plant without an identifiable
   master or stand-alone inverter is not offered; an account without such a
   plant stops with a clear message. Each plant line names the plant size
   (device count, `master/slave` when parallel) as reported by `devices/list`.
4. Home Assistant then shows its **"Name and assign"** dialog: name and area —
   Home Assistant's own logic, not the integration's.

### Local Modbus TCP

1. Add integration → **Connection type: Local TCP** → **Submit**. No YAML
   `modbus` hub is required. The verified register profile `ivgm8k_v1`
   (IVGM8K, see [`docs/MODBUS_REGISTER_MAP.md`](docs/MODBUS_REGISTER_MAP.md))
   ships with the integration; while no verified profile is registered at all,
   this first dialog already answers `no_verified_profiles` and the device form
   stays closed.
2. Per inverter enter **IP address**, **port** (502 by default), **plant name**
   (same name = same plant), optional **Modbus unit** (1 by default) and
   optional device name. Wrong input is reported on the field
   (`invalid_host`, `invalid_port`, `invalid_unit_id`); an address pair that an
   existing entry already uses is rejected with `endpoint_taken`.
3. The dialog reads the device once and matches the register profile from the
   reported model. A model without a unique verified profile reports
   `modbus_profile_unmatched` (or `no_verified_profiles` when none is
   registered) instead of guessing. An unreachable address reports
   `modbus_cannot_connect`.
4. Answer **Add another device?** for further inverters; the confirmation step
   lists the merged plants before the entry is created.

> **Token lifetime:** set by the cloud, currently about three weeks. The
> integration refreshes the token automatically 60 s before it expires. Only a
> rejected refresh (401/403) starts the reauth flow; 5xx and timeouts count as
> connection errors. No password is stored.

---

## Automatic dashboard

When setting up an account, the integration automatically creates a Lovelace
dashboard in the sidebar. It uses **all** sensors of the account and has three
views, plus a fourth when controls are enabled:

- **Overview:** live power as tiles (solar, battery, grid, SOC), power history,
  SOC history and the device reports from the attributes (running mode, last
  report, data source, serial number).
- **Energy:** all six kWh counters, daily and monthly balances, and a power
  balance over seven days.
- **Diagnostics:** device model, status, collector serial number, operating
  mode (setting), the four SOC limits and both current limits as gauges. This
  view is read-only.
- **Controls** (with the option): operating mode and the six writable limits,
  with the rules from the section above. Local TCP devices get the same
  editable card (one Controls view per writable device).

The dashboard can be enabled or disabled via **Configure → "Create a dashboard
in the sidebar for this account"**. Details:
[`docs/how-to/dashboard.md`](docs/how-to/dashboard.md).

---

## Energy Dashboard

The integration provides the required `kWh` sensors directly.
In the HA Energy Dashboard (**Settings → Energy**), choose the matching sensors:

| Dashboard field | Sensor |
| --- | --- |
| Solar production | Solar energy |
| Grid consumption | Grid import energy |
| Return to grid | Grid export energy |
| Energy into battery | Battery charge energy |
| Energy from battery | Battery discharge energy |

Home consumption is derived from the other values automatically and does not
need to be assigned. The integration also exposes it as its own
`Home consumption energy` sensor, for example for custom cards.

---

## Options

After setup via **Configure**:

| Option | Default | Description |
| --- | --- | --- |
| Polling interval | 60 s | How often HA queries the Felicity Cloud (30–900 s) |
| Grid power sign convention | Positive = import | Sign of the grid power and energy sensors |
| Create a dashboard in the sidebar for this account | On | Automatic Lovelace dashboard for this account |
| Enable controls (write settings to the inverter) | On | Writing entities (operating mode, SOC and current limits) |

Changes reload the config entry. Details:
[`docs/how-to/options.md`](docs/how-to/options.md).

---

## Error behaviour

| Situation | Behaviour |
| --- | --- |
| A measurement is missing | That sensor becomes `unknown` |
| HTTP 401/403 or token expired | `ConfigEntryAuthFailed` → reauth flow |
| Open API rejects the token for one endpoint | That endpoint degrades (warning), diagnostics stay `unknown`, no reauth |
| Timeout / HTTP 5xx | `UpdateFailed` → all sensors `unavailable` |
| Rate limit (HTTP 429) | `UpdateFailed` → `unavailable`, next attempt after interval |
| Demo mode | Simulated values |
| Invalid credentials | No fallback to demo |

---

## Multiple accounts and inverters

One config entry represents one Felicity account; every plant of the account
becomes its own subentry with its own device, sensor set and dashboard. Several
entries run fully independently. Details:
[`docs/how-to/multi-account.md`](docs/how-to/multi-account.md).

---

## Cloud endpoints

A separate page lists every endpoint the integration calls, what it sends, which
fields it reads and how far each one is implemented:
[`docs/reference/api-endpoints.md`](docs/reference/api-endpoints.md). It
separates "used today" from "prepared, not connected".

---

## Development

```bash
python -m venv .venv && .venv/Scripts/activate   # Windows
pip install -r requirements_test.txt
python scripts/check_repository.py
python -m pytest -q
python -m ruff check .
python -m ruff format --check .
```

---

## Repository structure

```
custom_components/felicity_energy/
  __init__.py       Setup, runtime data, token persistence, migration
  api_cloud.py      Cloud client, parsing, demo simulation
  open_api.py       Models and parsers for the documented Open API
  parsing.py        Shared number and date parsing
  config_flow.py    UI setup, reauth, options
  coordinator.py    Polling and error translation
  dashboard.py      Auto Lovelace dashboard per config entry
  energy.py         Persistent kWh integrators
  sensor.py         Power, SOC, energy and diagnostic sensors
  const.py          Constants, API paths, defaults
  manifest.json     HA metadata
  translations/     en.json, de.json, zh-Hans.json
scripts/
  check_repository.py  Metadata, version and translation checks
.github/workflows/    GitHub Actions: CI, docs, release
tests/              pytest suite
docs/               Architecture, how-to guides, reference (EN + DE)
```

---

## CI/CD

GitHub Actions (`.github/workflows/`):

- **CI** (`ci.yml`): metadata check, Ruff and pytest on every push and pull
  request against `main`.
- **Docs** (`docs.yml`): builds the MkDocs site and publishes it to GitHub Pages
  at <https://felicity-solar.github.io/ha-felicity/> (enable Pages with source
  "GitHub Actions" in the repository settings).
- **Release** (`release.yml`): tag `v*` → verify versions, Ruff and pytest →
  build `felicity_energy.zip` → publish a GitHub Release with the ZIP asset.

---

## Security

- No account password is stored or logged.
- Tokens are stored only in the HA config entry (`.storage/core.config_entries`).

---

## License

MIT – see [`LICENSE`](LICENSE).

## Contributing

Issues and pull requests: <https://github.com/felicity-solar/ha-felicity>

Please run `check_repository.py`, `pytest` and `ruff` locally before opening a PR.
