# How to change options

**Problem:** You want to adjust the polling interval, correct the sign of the
grid power, or enable/disable the automatic dashboard — without setting up the
integration again.

---

## Steps

1. Open **Settings → Devices & Services**.
2. Find the **Felicity Energy** card.
3. Click **Configure**.
4. Adjust the option you want (see the table below).
5. Click **OK**.

The config entry reloads immediately. All sensors are `unavailable` for one
polling cycle, then everything runs normally again.

<!-- screenshot: options dialog -->

---

## Options

| Option | Default | Range / values | Effect |
|---|---|---|---|
| **Polling interval** | 60 s | 30–900 s | How often HA polls the Felicity Cloud |
| **Grid power sign convention** | Positive value = grid import | Positive import / Positive export | Inverts the sign of all grid sensors |
| **Create a dashboard in the sidebar for this account** | On | On / Off | Creates or removes the Lovelace dashboard for this account |
| **Enable controls (write settings to the inverter)** | On | On / Off | Creates the writing entities (operating mode, SoC and current limits); switching off removes them — see [controls.md](controls.md) |

---

## Notes

### Polling interval

- **30 s** — maximum freshness; increases API traffic. Only use it when the
  Felicity Cloud does not answer with HTTP 429.
- **60 s** — default; matches the granularity of the Energy Dashboard well.
- **300 s or more** — reduces API calls; useful when many other cloud
  integrations are running.

### Sign of the grid power

Felicity inverters report grid power differently depending on the firmware. If
your grid sensor shows negative values on import and positive values on export,
set the option to **Positive value = grid export**. The energy sensors
(`grid_import_energy`, `grid_export_energy`) always stay physical — only the
display of the power sensors follows the option.

### Dashboard

When the option is disabled, the existing dashboard is removed from the sidebar
and the stored Lovelace data is deleted. Enabling it again creates a new
dashboard with the current entity IDs.

Details on the dashboard: [dashboard.md](dashboard.md).
