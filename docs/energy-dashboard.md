# Energy Dashboard

The integration provides all required `kWh` sensors directly.
No template or Riemann-sum helpers are needed.

---

## Configuration

1. Open **Settings → Energy**.
2. Assign the Felicity sensors to the matching slots:

| Dashboard field | Sensor |
| --- | --- |
| Solar production | Solar energy |
| Grid consumption | Grid import energy |
| Return to grid | Grid export energy |
| Energy into battery | Battery charge energy |
| Energy from battery | Battery discharge energy |

Home consumption is derived from the other values automatically. The integration
also exposes it as its own `Home consumption energy` sensor.

<!-- screenshot: energy dashboard configuration -->

---

## Result

<!-- screenshot: energy dashboard with felicity data -->

---

## How the energy values are calculated

With Open API access the six counters come from the **inverter's own day
record** (`deviceDataEnergy`, one device, one day). The API returns the running
total of that day, so the sensor shows exactly that value: it rises during the
day and drops back to ~0 at midnight. Home Assistant treats the drop as a meter
reset and keeps the long-term sum correct.

Mapping (customer, 2026-11-20):

| Counter | Field |
| --- | --- |
| Solar PV | `generateEnergy` |
| Grid import | `gridInput` |
| Grid export | `feedOutput` |
| Battery charged | `batCharEnergy` |
| Battery discharged | `batDisEnergy` |
| Home consumption | `gridTiedEnergy` |

Without Open API access the integration falls back to integrating the live
power values (trapezoid rule, `power × time`); the fallback also covers
accounts whose energy endpoint is rejected:

- The totals are stored in `.storage/felicity_energy.<entry_id>.energy` and survive
  Home Assistant and container restarts.
- A missing power value does not produce energy for that interval. After a gap
  longer than `max(300 s, poll interval)` the integrator restarts instead of
  extrapolating the old power value across the gap.
- Battery power is split into charge and discharge internally, grid power into
  import and export. These channels are always physical — only the displayed
  power sign follows the option.

### Counters after the 0.13.6-0.13.8 updates

0.13.6 switched the live values to the selected device and 0.13.13 finalised
the counters: they show the device's day total of `deviceDataEnergy` for the
selected inverter - the same number the Fsolar app shows.

When the counters are reset (a new `DATA_EPOCH`), the integration also
**clears the long-term statistics** of the six energy sensors once - otherwise
the old, wrong values would stay in the charts. If the recorder is not
available, nothing happens; the statistics can then be cleared per entity in
**Developer tools → Statistics** (*Clear statistics*).

## Signs

The energy sensors are always positive and never need inverting. Only if the
**power** sensors are used in the Energy Dashboard as well:

- Grid power: positive = import, negative = export.
- Battery power: positive = charging, negative = discharging. The Energy Dashboard
  expects the opposite direction for battery power in some places — use the
  invert option in the UI or leave the optional power field empty.
- Solar power: always positive.

## Demo instance

In the demo mode of the integration the native energy sensors are already
configured in the Energy Dashboard. The actual entity IDs depend on the device name
and language; the dashboard selects sensors by their display name. The demo values
are simulated and the counters start at 0 on first setup.

## Troubleshooting

| Problem | Cause / fix |
| --- | --- |
| Energy sensors are missing | The integration is older than 0.2.0; update it and restart Home Assistant. |
| Sensors cannot be selected in the Energy Dashboard | Wait for the first statistics (5–10 min); check **Developer Tools → Statistics**. |
| Counter stays at 0 | Check the power sensors; the energy sensors need successful polls. |
| Values jump or restart | The config volume or the energy store was deleted; `total_increasing` treats the restart as a reset. |
| Battery energy swapped | The energy sensors are fixed; verify that "energy into battery" points at **Battery charge energy** and "energy from battery" at **Battery discharge energy**. |
| Values missing after a release update | Wait until container and integration have restarted; the totals are restored from the store. |

## Older versions

Before 0.2.0 there were only power sensors; template and Riemann-sum helpers were
needed. Since 0.2.0 that is gone — the helpers can be removed once the native
energy sensors are selected in the dashboard.
