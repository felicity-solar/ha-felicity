# AGENTS.md

Guidelines for humans and AI agents working in this repository.

## 1. Project overview

- Repository: `https://github.com/felicity-solar/ha-felicity`
- Domain: `felicity_energy`
- Type: Home Assistant custom integration (HACS-compatible)
- Language: Python 3.13, asyncio, aiohttp
- Data sources: Felicity Cloud and local Modbus TCP (`local_polling`)
- Current version: `0.20.0`

Writable entities (`select`/`number`) are on by default and follow the
rules in §3.6; only an explicit `enable_controls: false` removes them.
Account passwords are never stored.

## 2. Repository layout

```text
custom_components/felicity_energy/   Production code
tests/                               pytest suite
docs/DESIGN.md                       Architecture and operation
scripts/check_repository.py          Metadata, version and translation checks
.github/workflows/                   CI, docs (GitHub Pages), release
```

## 3. Binding rules

### 3.1 Data quality

1. **Never invent `0`.** A missing measurement is `None` and becomes `unknown`
   in HA.
2. **No stale-data fallback.** When a poll fails, all entities must become
   `unavailable`.
3. **Demo only without real credentials.** A configured but invalid token must
   never silently switch to demo values.
4. **Auth errors are not connection errors.** `FelicityAuthError` becomes
   `ConfigEntryAuthFailed`, everything else becomes `UpdateFailed`.
   **Open API exception:** the legacy endpoints were withdrawn on 2026-12-08,
   so there is no second data path anymore. If `/openApi/**` rejects the token
   (HTTP 401/403 or `code: 998`), the affected endpoint degrades per session to
   "unavailable" (warning in the log, diagnostic values `unknown`) — for
   `devicePowerData` the poll ends in `FelicityNoDataError`, not in a reauth
   loop. Token expiry is handled via the refresh path (`FelicityAuthError` →
   reauth). `FelicityOpenApiAccessError` exists for this.
5. **Energy counters do not invent energy.** Missing power pauses the affected
   channel; long gaps are not extrapolated. Totals are persisted in `.storage`
   and are `total_increasing`.

### 3.2 Security

1. Do not collect, store or log passwords.
2. Never write tokens into logs, error messages or PR bodies.
3. PR credentials are disposable credentials; the long-lived token stays on the
   server.
4. Validate PR numbers numerically before using them in shell paths.
5. No `eval`/`exec` constructs with external input.

### 3.3 Home Assistant patterns

- `ConfigFlow` + `OptionsFlow` instead of YAML configuration.
- `DataUpdateCoordinator` + `CoordinatorEntity`.
- `async_forward_entry_setups` / `async_unload_platforms`.
- `entry.runtime_data` for shared runtime objects.
- `ConfigEntryAuthFailed` for reauth, `UpdateFailed` for temporary errors.
- `DeviceInfo` with stable `identifiers`.
- `_attr_has_entity_name = True` and stable `unique_id`s.
- No blocking I/O calls in the event loop.

### 3.4 Translations

- `strings.json` is the English source.
- `translations/en.json` must be identical to `strings.json`.
- `translations/de.json` must contain the same keys.
- Always add new config-flow fields in all three files.

### 3.5 Versioning

On a release, the following must match:

- Git tag `vX.Y.Z`
- `custom_components/felicity_energy/manifest.json` → `version`
- `custom_components/felicity_energy/const.py` → `VERSION`
- `pyproject.toml` → `project.version`
- new section in `CHANGELOG.md`

### 3.6 Writing (controls, opt-in)

The customer approved controls on 2026-11-13
(`docs/OPEN_API_QUESTIONS.md` §14). Binding:

1. **On by default, can be disabled.** The customer enabled controls by default
   on 2026-11-17. Only an explicit `enable_controls: false` removes the
   entities; a missing option value means on.
2. **Read first, write later.** Before every write, the current value is read.
   If it is already set, nothing happens: no POST, no quota consumed (customer
   answer 4.2, "read first, write later"). If the current value cannot be read,
   the write is **aborted** — never write blindly.
3. **Only master (`deviceRole 2`) and stand-alone (`0`).** Slave (`1`) and an
   unknown role are rejected locally — never write on suspicion. The same
   applies to device families: `operatedMode` has different labels per model.
   Primary source is `deviceSetting/params` (enum labels from the device),
   fallback is the confirmed profile in `families.py`. Without either, no
   `select` is created, but a repair issue (`unknown_device_family`) with model
   and serial number.
4. **At most two writes per minute per device**, shared across all entities of
   an account (`controls.DeviceWriteController`).
5. **Only the changed field** goes into `content`; no batch update.
6. **Validate before POST.** Limits come from `deviceSetting/params` (`rang`);
   the documented ranges are only fallback.
7. **No optimistic state.** After the POST, the value is read again after 30 s.
   If the value stays the same, the write failed — that is visible and
   intended.
8. `WriteRejected`/`WriteThrottled` become `HomeAssistantError`, never a
   silent success.

## 4. Development commands

```bash
# Setup
python -m venv .venv
.venv/Scripts/activate        # Windows
source .venv/bin/activate     # Linux/macOS
pip install -r requirements_test.txt

# Tests
python -m pytest -q
python -m pytest tests/test_api_cloud.py -q
python -m pytest -q -k oauth2

# Metadata, versions, translations
python scripts/check_repository.py

# Linting
python -m ruff check .
python -m ruff format .
python -m ruff format --check .
```

Before every commit, tests and Ruff must pass.

## 5. API changes

When a new cloud field is supported:

1. Add the alias in `build_snapshot()` (preferably before generic names).
2. Add a unit test with a realistic response.
3. Check whether the value can remain `None`.
4. Update `docs/DESIGN.md` section 4.3.

When a new endpoint is used:

1. Add the path in `const.py`.
2. Check error handling for auth/connection/API errors.
3. Add a test with an error response and a success response.
4. Consider privacy and rate limits.

## 6. Config flow changes

- Every new real mode must validate before creating the entry.
- Errors must map to the existing translation keys.
- Reauth must work for the new mode or abort cleanly.
- Unique-ID logic must not create duplicates.
- OAuth2 always with PKCE and state validation.

## 7. Tests

- New logic needs a test that runs without network.
- HTTP tests use `FakeSession`/`FakeResponse` or `aioclient_mock`.
- Never commit real tokens, serial numbers or credentials.
- For time dependence use `time_source` or `freezer`.
- Windows: `tests/conftest.py` disables socket protection only there.
  Do not carry this exception over to Linux.

## 8. GitHub Actions

- `.github/workflows/ci.yml`: `scripts/check_repository.py`, `ruff check`,
  `ruff format --check` and `pytest` on push and pull request to `main`.
- `.github/workflows/docs.yml`: builds the MkDocs site and publishes it via
  GitHub Pages at `https://felicity-solar.github.io/ha-felicity/`
  (the Pages source "GitHub Actions" must be enabled in the repository).
- `.github/workflows/release.yml`: on tag `v*`, verify versions, run tests and
  Ruff, build `felicity_energy.zip` and publish it as a GitHub release asset.
- No internal servers, SSH access or private certificates in the repository.

## 9. Release

- Releases only via a tag `v*`.
- `release.yml` checks version, tests and Ruff.
- ZIP structure: integration files (`manifest.json`, `__init__.py`, …) at the
  ZIP root — HACS `zip_release` extracts the asset directly into
  `custom_components/felicity_energy/`; manual installs extract the ZIP
  contents into that directory.
- Generate the release body from `CHANGELOG.md`.
- Before the tag: merge the PR, CI green, changelog updated.
- After the tag: GitHub release with `felicity_energy.zip` (HACS `zip_release`).

## 10. Definition of Done

A change is done when:

- [ ] tests added/adjusted and green,
- [ ] `ruff check` and `ruff format --check` green,
- [ ] translations complete,
- [ ] documentation updated (README/DESIGN/CHANGELOG),
- [ ] no secrets or real tokens in the diff,
- [ ] for controls: read-before-write, master guard, rate limit, range
      validation and read-back tested, option on by default,
- [ ] CI green on GitHub Actions,
- [ ] for a release: versions consistent, tag set and GitHub release ZIP
      available.
