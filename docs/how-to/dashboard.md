# Automatic dashboard

When an account is set up, the integration creates a Lovelace dashboard in the
sidebar automatically — one per plant subentry. There is no aggregated "(all
plants)" dashboard: it showed the selected inverter's (host) values instead of
plant-wide values and was removed on 2026-12-17.

---

## What the dashboard contains

Every dashboard has three views and uses all sensors of the account:

### Overview

| Card | Content |
|---|---|
| **Tiles** | Solar, battery, grid and state of charge as `tile` cards with colour and icon |
| **Live power** | Solar PV, battery (+ charging / − discharging), grid (+ import / − export), SoC |
| **Power history (24 h)** | 5-minute average for solar, battery and grid |
| **Battery state of charge (24 h)** | SoC history in percent |
| **Device messages** | Attributes `work_mode`, `last_reported`, `source`, `device_sn` |

### Energy

| Card | Content |
|---|---|
| **Energy counters** | All six kWh sensors (solar, grid import/export, battery charge/discharge, home consumption) |
| **Daily energy (7 days)** | Bar chart of the daily totals |
| **Monthly energy (12 months)** | Bar chart of the monthly totals |
| **Power balance (7 days)** | Hourly average of solar, battery and grid |

### Diagnostics

| Card | Content |
|---|---|
| **Note** | The values come from the Open API and are read-only |
| **Device** | Model, status, collector serial number, operating mode (setting) |
| **SOC limits** | Four `gauge` cards (grid/generator, start/end) |
| **Current limits** | Two `gauge` cards for the maximum charge and discharge current |
| **All diagnostic values** | Full list of all ten diagnostic sensors |

If a value is missing, Home Assistant shows `unknown`; an account without Open
API access keeps the live and energy values, only the diagnostics stay
`unknown`.

The six `gauge` cards sit inside a `conditional` card and only appear once their
entity has a value. For `unknown`, the Home Assistant gauge card otherwise keeps
rendering "Entity is non-numeric" — for accounts without Open API access the
diagnostics view would be a wall of errors. The full list below it still shows
the sensors as `unknown`.

<!-- screenshot: auto-generated dashboard -->

---

## Enabling or disabling the dashboard

### During the first setup

The dashboard is created during setup by default. If you do not want it:

1. After setting up the integration: open **Configure**.
2. Turn off **"Create a dashboard in the sidebar for this account"** → **OK**.
3. The dashboard is removed from the sidebar.

<!-- screenshot: options toggle for dashboard -->

### Enabling it later

1. **Settings → Devices & Services** → Felicity Energy card → **Configure**.
2. Turn on **"Create a dashboard in the sidebar for this account"** → **OK**.
3. The config entry reloads and the dashboard appears in the sidebar immediately.

### Disabling it later

Same steps as above, switch the option off. The Lovelace dashboard is removed
from the sidebar and the stored dashboard data is deleted.

---

## One dashboard per plant

Every plant of an account gets its own dashboard; its name in the sidebar is the
subentry title. The bundled dashboard shows the selected inverter's values; the
sum-of-inverters `plant_*` sensors remain available as entities but are no
longer part of the dashboard. With several config entries (e.g. two Felicity
accounts, or demo + real account) the entries do not share dashboards either —
each one brings its own set. The `create_dashboard` option removes or recreates
all of them at once.

<!-- screenshot: sidebar with two felicity dashboards -->

---

## Customising the dashboard manually

The automatically created dashboard is a normal Lovelace storage dashboard. It
can be customised freely via **three-dot menu → Edit dashboard**.

> **Note:** When the config entry reloads (e.g. after an option change), the
> dashboard configuration is updated with the current entity IDs and
> **overwrites manual changes**. Keep your own customisations in a separate
> dashboard.

---

## Technical background

The dashboard is registered directly in the HA Lovelace system — without
touching `.storage` files manually. The URL has the form
`/felicity_energy-<entry-id-prefix>`, e.g. `/felicity_energy-01m67kzx`.
