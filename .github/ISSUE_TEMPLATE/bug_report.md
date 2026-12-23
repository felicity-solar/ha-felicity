---
name: Bug Report
about: Something is not working as expected
labels: bug
---

## Describe the bug

A clear description of what is not working.

## Steps to reproduce

1.
2.
3.

## Expected behaviour

What you expected to happen.

## Actual behaviour

What actually happens. Include sensor states (`unavailable`, `unknown`, unexpected values).
With several plants, please name the plant (subentry) the problem belongs to.

## Environment

- Home Assistant version:
- Integration version (from `custom_components/felicity_energy/manifest.json`):
- Authentication mode: Login / Demo
- Plants configured (names or IDs):
- Inverter model per plant (if known):
- Is the account enabled for the Felicity Open API? yes / no / unknown

> **Note:** status, settings, temperatures and alarms come from the Felicity
> Open API. If the account is not enabled for it, those sensors stay `unknown`
> while the live and energy values keep working — that is expected, not a bug.

## Relevant log entries

Enable debug logging first:

```yaml
logger:
  default: warning
  logs:
    custom_components.felicity_energy: debug
```

Then paste the relevant lines from **Settings → System → Logs**:

```
paste log output here
```

> **Important:** Remove or redact any tokens, e-mail addresses and passwords
> before posting.
