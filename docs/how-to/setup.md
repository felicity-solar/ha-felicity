# Installation & Setup

## Prerequisites

- Home Assistant 2025.1 or later
- Access to the Felicity Cloud (`shine.felicitysolar.com`)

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

<!-- screenshot: integration search -->

---

## Setup

### Which password do you need?

The integration signs in with the **Open API password**, not with the FSolar app
password. Felicity issues it per account, after an authorization step:

1. Ask Felicity (support or your installer) to enable **Open API access** for
   the account. End users cannot do this in the portal themselves.
2. Felicity authorizes the account and sends the **Open API password** to the
   applicant. It is a different value than the FSolar app password.
3. Enter the account's e-mail address and that password in Home Assistant.

The app password keeps working for the FSolar app and the web portal, but the
API rejects it (`code 1002006`). During Felicity's test phase the password can
still be requested by sending the account address to their support.

### Sign in with e-mail and password

1. Add integration.
2. One dialog collects everything:
   - **Server**: the Felicity Cloud node your account is registered on —
     **International** (default) or **Europe**. The node follows the account,
     not the location of the Home Assistant instance; accounts created through
     the European portal live on the Europe node. A wrong node is reported as
     wrong node is reported as "the Felicity Cloud refused this client generation"
     (`server_upgrade_required`), not as a wrong password.
   - **Authentication method**: sign-in with e-mail/password, or demo mode.
   - **E-mail address** and **Open API password** of the Felicity Cloud account
     (only needed for the sign-in mode; they stay empty in demo mode). See
     [Which password do you need?](#which-password-do-you-need).

   → **Submit**.
3. **Select plants** — only shown when the account has more than one plant.
   With exactly one plant the integration takes it automatically. One config
   entry represents the account, one subentry each plant; a plant without an
   identifiable master or stand-alone inverter is not offered. If the account
   has no such plant at all, the flow says so and stops.
4. Home Assistant then shows its own **"Name and assign"** dialog: give the
   device a name and optionally pick an area. This dialog belongs to Home
   Assistant, not to the integration — the integration only collects credentials.
   Further plants can be added later in **Settings → Devices & services →
   Felicity Energy** with **Add plant** (the + button next to **Add device**).

<!-- screenshot: login form -->
<!-- screenshot: Home Assistant name and assign dialog -->

> **Password handling:** the password is used once for the login and sent over
> TLS; on top of that it is RSA-encrypted with Felicity's public key before it
> leaves Home Assistant. Only the resulting access and refresh tokens are stored
> in the config entry.

> **Node hosts:** International uses `shine-api.felicitysolar.com` and
> `open-api.felicitysolar.com`, Europe uses `shine-api-eu.felicitysolar.com` and
> `open-api-eu.felicitysolar.com`. The node is fixed for an entry; to switch it,
> remove the entry and add the account again.

### If the sign-in is rejected

"The credentials were rejected" (`invalid_auth`) comes from the Felicity Cloud
itself: an unknown e-mail address, a wrong password, an account that is locked
after repeated attempts, or an account that lives on the other node. The
one-line warning in the Home Assistant log names the cloud's answer, e.g.
`Felicity Cloud rejected the login (code=1002006, message=Wrong password)`.
If the cloud answers with a different error (`api_error`), the message is not
about your input — check the log and the integration version.

### Demo mode

1. Add integration.
2. Choose **Demo mode (simulated values, no credentials)** → **OK**.

All sensors are created immediately with simulated values.

<!-- screenshot: auth mode selection -->

---

## After setup

- All sensors are immediately available.
- A dashboard appears automatically in the sidebar (enabled by default, can be
  switched off in the options).
- The sensors can be used in the [Energy Dashboard](../energy-dashboard.md).