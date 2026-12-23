# Error behaviour – reference

| Situation | Behaviour |
| --- | --- |
| A measured value is missing from the API response | Only that sensor becomes `unknown` |
| All power values are missing | `UpdateFailed` → all sensors `unavailable` |
| HTTP 401 / 403 / token expired | `ConfigEntryAuthFailed` → the reauth flow starts automatically |
| The Open API rejects the token, legacy accepts it | The affected Open API endpoint degrades (warning in the log): legacy values stay, diagnostic values `unknown`; no reauth |
| Timeout / DNS failure / HTTP 5xx | `UpdateFailed` → all sensors `unavailable` |
| Rate limit (HTTP 429) | `UpdateFailed` → `unavailable`, next attempt in the polling interval |
| Demo mode | Simulated values, source `demo` |
| Invalid credentials | No fallback to demo — the sensors stay `unavailable` |

## No "last known value" fallback

Stale values presented as current are more dangerous for automations than a
visible `unavailable`. That is why there is no fallback to the last known value.

## Reauth flow

On `ConfigEntryAuthFailed`, HA shows a banner "Re-authentication required"
automatically. How the reauth is carried out:
[reauth.md](../how-to/reauth.md).
