# Local debug environment

Runs Home Assistant in Docker with the `felicity_energy` integration mounted
from this checkout, plus `debugpy` for breakpoint debugging in CodeBuddy /
VS Code.

## Files

| File | Purpose |
| --- | --- |
| `Dockerfile.debug` | Official HA image + `debugpy` |
| `docker-compose.debug.yml` | Debug container (ports 8123 and 5678, source mount) |
| `configuration.yaml` | HA config template (debug logger, no `http:` block) |
| `config/` | Local HA config/state (gitignored, created on first run) |
| `../.vscode/launch.json` | `Attach to HA (Docker)` debug configuration |

## Quick start

From the repository root:

```bash
# 1. Prepare the HA config directory (first run only)
mkdir -p dev/config
cp dev/configuration.yaml dev/config/configuration.yaml

# 2. Stop other HA debug containers on 8123/5678 (only one can run)
docker ps --format '{{.Names}}' | grep -E 'felicity|ha-' || true

# 3. Build and start the debug container
docker compose -f dev/docker-compose.debug.yml up -d --build

# 4. Confirm debugpy is listening (HA waits for the debugger)
docker compose -f dev/docker-compose.debug.yml ps
```

In CodeBuddy / VS Code open the **Run and Debug** panel, select
**`Attach to HA (Docker)`**, and press **F5** (or the green ▶). HA then
starts and is available at <http://localhost:8123>.

Breakpoints: set them in `custom_components/felicity_energy/*.py` (for example
`__init__.py` `async_setup_entry`, `config_flow.py` `async_step_user`,
`coordinator.py` `_async_update_data`). Disable `Uncaught Exceptions` in the
Breakpoints panel so startup exceptions do not pause HA.

After changing source files, restart the container and attach again:

```bash
docker compose -f dev/docker-compose.debug.yml restart ha
```

Stop the environment:

```bash
docker compose -f dev/docker-compose.debug.yml down
```

## Notes

- The container mounts `custom_components/felicity_energy` into
  `/config/custom_components/felicity_energy`, matching the `pathMappings` in
  `.vscode/launch.json`.
- Only one container can bind ports 8123/5678 at a time. If another HA debug
  container (for example `felicity-ha-dev-debug`) is running, stop it first:
  `docker stop felicity-ha-dev-debug`.
- `dev/config/` is ignored by git; it holds onboarding data, `.storage` and
  the recorder database.
- Do not add an `http:` block to `configuration.yaml`; HA 2026.8+ rejects it
  and starts in recovery mode.
- `homeassistant.components.homeassistant_alerts` is set to `critical` in the
  logger config because the dev container may not have outbound internet; this
  only silences the HA alert feed poll. Account mode still needs working
  outbound HTTPS from the container (check Docker Desktop proxy settings if
  connections fail).
