# Monitoring several Felicity accounts or inverters

**Problem:** You have several Felicity accounts, or one account with several
inverters, and want separate sensor sets in Home Assistant.

---

## Adding a second account

Every config entry is a fully independent instance of the integration with its
own sensor set, its own coordinator and its own dashboard. There is no limit on
the number of entries.

1. Open **Settings → Devices & Services**.
2. **+ Add integration** → search for **Felicity Energy**.
3. Run the setup flow with the credentials of the second account.
4. HA creates automatically:
   - a new sensor set (entity IDs derived from the title of the config entry)
   - its own Lovelace dashboard in the sidebar (when the option is enabled)

<!-- screenshot: two felicity cards in integrations page -->

---

## Dashboards per account

When set up, every account automatically gets its own dashboard in the sidebar —
e.g. "Felicity Energy (Demo)" and "Felicity SN12345". That way you can watch the
values of each system separately without having to build your own dashboards.

The dashboard can be enabled or disabled per account via **Configure →
"Create a dashboard in the sidebar for this account"**. Details: [dashboard.md](dashboard.md).

---

## Telling the entries apart

HA names the config entry after the serial number of the detected device. Rename
it if needed:

1. **Settings → Devices & Services** → integration card → three-dot menu
   → **Rename**.
2. Enter a descriptive name (e.g. "Felicity South roof").

Entity IDs are assigned when the entity is first created. If **the device** is
renamed, Home Assistant derives the automatically assigned entity IDs again; the
bundled dashboard is rewritten along with them. If only a single entity is
renamed under **Settings → Entities**, its ID stays unchanged.

---

## One entry per account, one subentry per plant

Every config entry stands for **one Felicity account**. Each plant of the account
becomes its own subentry: its own device, its own sensor set and its own
dashboard. The plant ID is part of the subentry's `unique_id`; the account
fingerprint (base URL and e-mail) makes the entry unique.

- The same account cannot be set up twice — the second attempt is aborted as
  "already configured". The same e-mail address may exist on both cloud nodes,
  though: those are two different accounts and therefore two entries.
- Further plants of the same account are added later in **Settings → Devices &
  services → Felicity Energy** with **Add plant** (the + button next to **Add
  device**) or via the entry's three-dot menu; plants that are already connected
  are not offered again.
- A plant is only offered when a master or a stand-alone inverter can be
  identified for it. Otherwise the plant is skipped (with a hint in the log)
  instead of attaching an arbitrary device.

---

## Energy Dashboard with several sources

The HA Energy Dashboard supports several solar, battery and grid sources. Under
**Settings → Energy**, enter the sensors of each config entry into the matching
slots.
