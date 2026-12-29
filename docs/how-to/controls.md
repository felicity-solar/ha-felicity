# Enable controls

**Problem:** You want to change the operating mode, the charge/discharge limits
or the maximum battery current from Home Assistant without opening the Felicity
app.

> **On by default.** Controls exist from the start; you can switch them off in
> the options at any time. Nothing is written until you press **Save**.

---

## Steps

Controls are on by default. Each cloud plant has one `select` and six `number`
entities (category *Configuration*), plus a **Controls** view on the dashboard.
Local TCP devices get the same entities and the same editable **Controls**
card; a plant with several inverters gets one Controls view per writable
device, targeting its own `device_key`.

To turn them off: **Settings → Devices & Services → Felicity Energy →
Configure** → disable **Controls** → save. The entities and their registry
entries are removed.

---

## Saving changes

Open the **Controls** view on the dashboard, move the sliders and press
**Save**. The form keeps the edits locally; nothing is sent before that. All
changed fields go out in **one** request, then the integration reads the values
back after 30 seconds.

Advanced users can call the same batch service directly:
`felicity_energy.set_settings` with `entry_id`, `plant_id` and a `settings`
object.


### Device page vs. dashboard card

The six numbers and the mode selector also appear on the device page
(*Configuration*). Editing them there applies the value **immediately** — that
is how Home Assistant entities work: setting an entity calls its service.

If you want a confirmation step, use the **Controls** view on the dashboard: it
collects every change locally, shows them as pending, and sends them together
when you press **Save**. The same batch is available as the service
`felicity_energy.set_settings`.

## What is written

| Entity | Field | Range (fallback) |
|---|---|---|
| Operating mode | `operatedMode` | Labels from the device |
| Grid charging start/stop SOC | `gridAutoStartChargeSoc`, `gridAutoExitChargeSoc` | 0–100 % / 5–100 % |
| Generator start/stop SOC | `genAutoStartChargeSoc`, `genAutoExitChargeSoc` | 0–100 % / 5–100 % |
| Maximum charge current | `batteryMaxChargedCurrent` | 0–55 A |
| Maximum discharge current | `batteryMaxDischargeCurrent` | 0–55 A |

The actual ranges and the mode labels come from the device
(`deviceSetting/params`). If the device reports no labels and the model family
is not confirmed, **no** mode select is created; **Settings → Repairs** shows a
notice with model and serial. The numeric entities remain available. Local TCP
uses the verified register profile (`modbus_profiles.py`); for IVGM8K the
profile uses the documented ranges and the single-unit `standalone` role, as
the protocol has no role register. Range validation still happens locally and
the value is read back from the device after 30 s.

---

## Rules the integration enforces

- **Read first:** if the value is already set, nothing is sent and no write
  budget is used.
- **Masters and stand-alone devices only.** Slaves and unknown roles are
  refused locally.
- **At most two writes per minute and device.**
- **Only the changed field** is sent to the device or cloud.
- **No invented values:** the value is read back after 30 seconds. If it did
  not change, the write failed — the entity keeps showing the value the device
  actually reports.

Commands sent to a master apply to the whole master-slave group.

---

## If something does not work

| Symptom | Cause / fix |
|---|---|
| No `select` for the mode | model family not confirmed and `params` has no labels → check the repair issue, report model/serial in a GitHub issue |
| No control entities | the **Controls** option is off |
| “Device … is a slave” | the configured device is a slave; only the master is writable |
| “At most 2 writes per 60 s” | rate limit; wait one minute |
| Value snaps back after setting | the device did not accept it (range, model, offline) |
| “Device role is unknown” | `devices/list` returned no role; reload the device, otherwise contact support |
| “Could not read the current setting” | the read-back of the current values failed; nothing was sent — check the connection/token and retry |
| “Not applied: …” | the device did not report the submitted value after 30 s; the form shows the actual value |
| A field shows “unknown” | the device reported no value for it; it is not 0 and nothing was assumed |
| Start SOC is not below stop SOC | set the start threshold lower than the stop threshold; nothing was sent |
