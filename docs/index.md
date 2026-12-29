# Felicity Energy for Home Assistant

Custom integration for **Felicity Solar** hybrid inverters and batteries.
It reads live values from the Felicity Cloud and provides eleven main plus sixteen
diagnostic sensors and a problem binary sensor.

Every value comes from the documented Open API (`/openApi/**`) on the node the
account lives on: the power values (including grid power with the `ctPower`
replacement) from `devicePowerData`, the diagnostics from `deviceDataBasic` and
`deviceSetting`, faults from `deviceDataWarn`, and the running state plus the
report timestamp from `deviceDataHistory` — see
[API Endpoints](reference/api-endpoints.md). The legacy `/device/**` endpoints
were withdrawn by Felicity on 2026-12-08.

**Repository:** <https://github.com/felicity-solar/ha-felicity>

---

## Sensors

| Sensor | Unit | Device Class | State Class |
| --- | --- | --- | --- |
| Solar generation power | `W` | `power` | `measurement` |
| Battery state of charge | `%` | `battery` | `measurement` |
| Battery charge/discharge power | `W` | `power` | `measurement` |
| Grid import/export power | `W` | `power` | `measurement` |
| House load | `W` | `power` | `measurement` |
| Solar energy | `kWh` | `energy` | `total_increasing` |
| Grid import energy | `kWh` | `energy` | `total_increasing` |
| Grid export energy | `kWh` | `energy` | `total_increasing` |
| Battery charge energy | `kWh` | `energy` | `total_increasing` |
| Battery discharge energy | `kWh` | `energy` | `total_increasing` |
| Home consumption energy | `kWh` | `energy` | `total_increasing` |

The house load is the device-reported home load (`meterPower`); grid power
comes from `acTtlInpower`, with the external CT as the zero/missing fallback.

The six energy sensors are integrated from the power values and stored
persistently. They can be used directly in the Energy Dashboard.

---

## Features

- **Polling** via the HA `DataUpdateCoordinator` (default 60 s, configurable 30–900 s).
- **Two authentication modes** — no account password is stored:
  - **Demo** — deterministic simulation, no credentials needed.
  - **Account** — sign in with your Felicity Cloud e-mail address and password.
    The login runs over TLS and the second step additionally RSA-encrypts the
    derived secret; only the resulting access and refresh tokens are stored,
    never the password.
- **Automatic dashboard** — after setup an optional Lovelace dashboard is created
  in the sidebar (one per account, enabled by default, switchable in the options);
  a fourth view for the opt-in controls appears when they are enabled.
- **Controls (on by default)** — operating mode (select) and six writable limits
  (grid/generator SOC, max charge/discharge current) for cloud and local TCP
  devices. Edit them in the dashboard form and press **Save**; only the changed
  fields are sent. Only masters/stand-alone devices, at most two writes per
  minute, read before writing and read back after 30 s.
- **Fast temperature history** — only the newest `deviceDataHistory` record is
  requested (`pageSize=1`), so the temperatures answer in well under a second
  instead of loading a whole day.
- **No invented zero values.** If a measurement is missing, the sensor becomes `unknown`. If the poll fails, **all** sensors become `unavailable` — never `0 W` or `0 %`.
- **Reauth flow** when the token can no longer be refreshed, plus **Reconfigure** in the three-dot menu to sign in again at any time.
- **Multi-account:** Multiple config entries can run simultaneously, each with its own sensor set and its own dashboard.

---

## Installation

### HACS (recommended)

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=felicity-solar&repository=ha-felicity&category=integration)

1. Add `https://github.com/felicity-solar/ha-felicity` as a custom repository
   in HACS (category **Integration**).
2. Install **Felicity Energy** and restart Home Assistant.
3. **Settings → Devices & Services → Add Integration → "Felicity Energy"**.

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

Copy `custom_components/felicity_energy` into your HA config directory and restart HA.

---

## Setup

### Demo mode

1. Add integration → one dialog opens; keep the method on **Demo mode (simulated
   values, no credentials)** and press **Submit**. The credential fields stay
   empty.

All sensors are created immediately with simulated values. Demo mode never
activates automatically when the cloud connection fails.

### Felicity Cloud account (production)

1. Add integration → one dialog collects everything:
   - **Server**: pick the cloud node your account is registered on —
     **International** (default) or **Europe**. The node belongs to the account,
     not to the location of your Home Assistant instance; accounts from the
     European portal live on the Europe node.
   - **Authentication method**: sign-in with e-mail and password.
   - **E-mail address** and **Password** (`https://shine.felicitysolar.com`).
2. The integration logs in with `POST /openApi/sec/login` (one step, RSA-encrypted
   password) and stores only the resulting access token and refresh token.
3. **Select plants** follows — and is skipped when the account has exactly one
   plant, which is taken automatically. A plant without an identifiable master
   or stand-alone inverter is not offered; an account without such a plant stops
   with a clear message.
4. Home Assistant then shows its **"Name and assign"** dialog: give the plant
   a name and, if you like, pick an area. This is Home Assistant's own dialog —
   the integration does not ask for these values again.

> **Token lifetime:** set by the cloud, currently about three weeks. The integration refreshes the token
> automatically 60 s before it expires. Only a rejected refresh (401/403) starts
> the reauth flow; 5xx and timeouts count as connection errors. No password is
> stored.

---

## Automatic dashboard

When setting up an account, the integration automatically creates a Lovelace
dashboard in the sidebar. It uses **all** sensors of the account in three views:

- **Overview:** live power as tiles (solar, battery, grid, SOC), 24 h power and
  SOC history, and the device attributes (running mode, last report, source,
  serial number)
- **Energy:** all six kWh counters, 7-day and 12-month deltas, 7-day power
  balance
- **Diagnostics:** device model, status, collector serial, operating-mode
  setting, the four SOC limits and both current limits as gauges and as a
  complete list

The dashboard can be enabled or disabled via **Configure → "Create a dashboard
in the sidebar"**. Details: [how-to/dashboard.md](how-to/dashboard.md).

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

Home consumption is derived from the other values automatically and does not need
to be assigned. The integration also exposes it as its own
`Home consumption energy` sensor, for example for custom cards.

---

## Which cloud endpoints are used?

A separate page lists every endpoint the integration calls, what it sends, which
fields it reads and how far each one is implemented — split into "used today"
(Open API only, since 2026-12-08) and "prepared, not connected":
[API Endpoints](reference/api-endpoints.md).

---

## Options

After setup via **Configure**:

| Option | Default | Description |
| --- | --- | --- |
| Polling interval | 60 s | How often HA queries the Felicity Cloud (30–900 s) |
| Grid power sign convention | Positive = import | Sign of the grid power and energy sensors |
| Create a dashboard in the sidebar for this account | On | Automatic Lovelace dashboard for this account |

Changes reload the config entry. Details: [how-to/options.md](how-to/options.md).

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
entries run fully independently.
Details: [how-to/multi-account.md](how-to/multi-account.md).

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
  open_api.py       Models and parsers for the Open API (not wired yet)
  parsing.py        Shared number and date parsing
  config_flow.py    UI setup, reauth, options
  coordinator.py    Polling and error translation
  dashboard.py      Auto Lovelace dashboard per config entry
  energy.py         Persistent kWh integrators
  sensor.py         Power, SoC and energy sensors
  const.py          Constants, API paths, defaults
  manifest.json     HA metadata
  translations/     en.json, de.json
scripts/
  check_repository.py  Metadata, version and translation checks
.github/workflows/    GitHub Actions: CI, docs, release
tests/              pytest suite (110 tests)
docs/               Architecture, how-to guides, reference (EN + DE)
```

---

## CI/CD

- **CI**: metadata check, Ruff and pytest on every push/PR via GitHub Actions.
- **Docs**: MkDocs site deployed to GitHub Pages at
  <https://felicity-solar.github.io/ha-felicity/>.
- **Release**: Tag `v*` → build ZIP → GitHub Release with `felicity_energy.zip`.

---

## Security

- No account password is stored or logged.
- Tokens are stored only in the HA config entry (`.storage/core.config_entries`).

---

## License

MIT – see [LICENSE](LICENSE).

## Contributing

Issues and pull requests: <https://github.com/felicity-solar/ha-felicity>

Please run `check_repository.py`, `pytest` and `ruff` locally before opening a PR.
