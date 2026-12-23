# How to reauthenticate after a failed token refresh

**Problem:** Home Assistant shows a warning banner "Re-authentication required" for the
Felicity Energy integration, or all Felicity sensors are `unavailable` and the log contains
`ConfigEntryAuthFailed`.

---

## When does this happen?

The integration stores an access token and a refresh token from the Felicity Cloud login.
It refreshes the access token 60 s before it expires. Reauthentication is only needed when
that refresh fails — for example because the refresh token expired, the password was
changed, or Felicity revoked the session server-side. The integration never falls back to
Demo mode or fabricates stale values.

---

## Steps

1. Open **Settings → Devices & Services**.
2. Find the **Felicity Energy** integration card that shows the warning.
3. Click the banner link **Re-authentication required**.
4. Confirm the dialog **Renew Felicity Energy credentials**.
5. Enter the e-mail address and password of your Felicity Cloud account.
6. **Submit**.

(To renew credentials *before* HA shows a warning, use **Reconfigure** in the
three-dot menu — see the next section. It opens the login form directly, without
the confirmation dialog.)

Home Assistant performs a real login against the Felicity Cloud Open API before saving.
If the credentials are rejected, the dialog stays open with an error message; the existing
entry and its sensors are left untouched.

---

## Re-login at any time (no warning shown)

Reauthentication only appears once a poll failed with `ConfigEntryAuthFailed`. If you want
newer credentials earlier — for example after changing the Felicity password, or to renew
the session before it lapses — use **Reconfigure**:

1. **Settings → Devices & Services → Felicity Energy**.
2. Three-dot menu → **Reconfigure**.
3. The login form opens directly (no confirmation step): enter e-mail address and
   password, then **Submit**.

The entry keeps its identity: entity IDs, history and the dashboard stay
untouched. Reconfigure only re-logs into the **same** account — entity IDs and
the persisted kWh totals are bound to the entry, so switching accounts is not
supported; add a new integration for a different account instead. The single
exception is an entry migrated from 0.2.x, which never stored an e-mail address:
it adopts whatever account is entered once.

---

## After reauth

All sensors resume normal operation within the next polling interval (default 60 s).
Only the stored tokens are replaced, so entity history is preserved.

---

## Preventing frequent reauthentication

The cloud sets the token lifetime (currently about three weeks); tokens are refreshed automatically. Reauth becomes
necessary when:

- the refresh token expires (the integration was offline for longer than its lifetime),
- you change the password of the Felicity Cloud account,
- Felicity rotates or revokes the session server-side.

The Felicity Cloud does not publish a long-lived token endpoint, so there is no
permanent credential to configure.
