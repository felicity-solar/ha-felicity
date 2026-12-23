"""Read (and optionally write) the Felicity device settings from a live account.

The default run is strictly read-only. It reads the account token from a Home
Assistant config entry (no token is printed), resolves the device role and the
numeric ``typeCode``/``subTypeCode`` from ``devices/list`` and shows what
``deviceSetting/params`` reports for the seven writable fields.

A write is opt-in (``--write``) and needs ``--yes``; it re-reads after 35 s and
reverts the old value unless ``--no-revert`` is given. Only masters and
stand-alone devices are accepted. Use it on the customer's test device only,
after the confirmation in the WeChat group (OPEN_API_QUESTIONS.md §14).

Examples::

    python scripts/live_controls_probe.py
    python scripts/live_controls_probe.py \
        --field grid_auto_start_charge_soc --write 25 --yes
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

import aiohttp

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from custom_components.felicity_energy.api_cloud import (  # noqa: E402
    FelicityApiClient,
    FelicityClientConfig,
)
from custom_components.felicity_energy.const import (  # noqa: E402
    AUTH_MODE_LOGIN,
    DEFAULT_API_BASE_URL,
)
from custom_components.felicity_energy.controls import (  # noqa: E402
    SETTING_FIELDS,
    DeviceWriteController,
)
from custom_components.felicity_energy.open_api import DeviceRole  # noqa: E402

DEFAULT_STORAGE = (
    Path(os.environ.get("HA_CONFIG_DIR", "/config")) / ".storage/core.config_entries"
)
READ_BACK_SECONDS = 35
REVERT_WAIT_SECONDS = 61


def _account(
    storage: Path, username: str | None
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Pick the Felicity account entry and its first plant subentry."""
    payload = json.loads(storage.read_text(encoding="utf-8"))
    for entry in payload["data"]["entries"]:
        if entry.get("domain") != "felicity_energy":
            continue
        if entry.get("data", {}).get("auth_mode") != AUTH_MODE_LOGIN:
            continue
        if username and entry["data"].get("username") != username:
            continue
        subentry = (entry.get("subentries") or [{}])[0]
        return entry, subentry.get("data", {})
    raise SystemExit(f"No Felicity login entry found in {storage}")


def _summarise(
    devices: list[Any], params: Any, setting: Any, role: DeviceRole | None
) -> None:
    print("Devices:")
    for device in devices:
        print(
            f"  {device.device_sn}  {device.model or '?':<24} "
            f"type={device.device_type or '?'}/{device.type_code or '?'}"
            f"/{device.sub_type_code or '?'}  role={device.role}  "
            f"status={device.status}"
        )
    writable = role in (DeviceRole.MASTER, DeviceRole.STANDALONE)
    print(f"Role: {role} ({'writable' if writable else 'blocked'})")
    print(f"Params: {len(params.ranges)} numeric ranges, labels={params.mode_labels}")
    print("Ranges:")
    for key, field in SETTING_FIELDS.items():
        reported = params.ranges.get(field.api_field)
        bounds = (
            f"{reported.min_value:g}..{reported.max_value:g}"
            if reported is not None
            else f"fallback {field.min_value:g}..{field.max_value:g}"
        )
        print(f"  {key:<32} {bounds:>14} {field.unit or ''}")
    print("Current:")
    for key in SETTING_FIELDS:
        print(f"  {key:<32} {getattr(setting, key, None)}")
    print(f"  {'operated_mode':<32} {setting.operated_mode}")


async def _run(args: argparse.Namespace) -> int:
    entry, subentry = _account(Path(args.storage), args.username)
    data = entry["data"]
    config = FelicityClientConfig(
        auth_mode=AUTH_MODE_LOGIN,
        api_base_url=args.base_url,
        access_token=data["access_token"],
        refresh_token=data.get("refresh_token"),
        token_expires_at=data.get("token_expires_at"),
        plant_id=subentry.get("plant_id"),
        device_sn=subentry.get("device_sn"),
    )
    plant_id = args.plant_id or subentry.get("plant_id")
    device_sn = args.device_sn or subentry.get("device_sn")
    if not plant_id or not device_sn:
        raise SystemExit("Plant id and device serial are required")

    async with aiohttp.ClientSession() as session:
        client = FelicityApiClient(session, config)
        devices = await client.async_get_plant_devices(plant_id)
        role = await client.async_get_device_role(plant_id, device_sn)
        type_code, sub_type_code = await client.async_get_device_type_codes(
            plant_id, device_sn
        )
        params = (
            await client.async_get_device_setting_params(type_code, sub_type_code)
            if type_code and sub_type_code
            else None
        )
        setting = await client.async_get_device_setting(device_sn)
        if params is None:
            raise SystemExit("No numeric type codes for this device")
        _summarise(devices, params, setting, role)

        if args.write is None:
            return 0

        if not args.yes:
            raise SystemExit("Refusing to write without --yes")
        controller = DeviceWriteController(client)
        key = args.field
        before = getattr(setting, key)
        print(f"\nWriting {key}: {before} -> {args.write}")
        await controller.async_write_number(
            key, args.write, plant_id=plant_id, device_sn=device_sn
        )
        await asyncio.sleep(READ_BACK_SECONDS)
        after_setting = await client.async_get_device_setting(device_sn)
        after = getattr(after_setting, key)
        print(f"Read-back after {READ_BACK_SECONDS} s: {after}")
        if after != args.write:
            print("FAILED: the device did not accept the value")
            return 1
        if before is not None and before != after and args.revert:
            print(f"Reverting to {before} in {REVERT_WAIT_SECONDS} s")
            await asyncio.sleep(REVERT_WAIT_SECONDS)
            await controller.async_write_number(
                key, before, plant_id=plant_id, device_sn=device_sn
            )
            await asyncio.sleep(READ_BACK_SECONDS)
            reverted = getattr(await client.async_get_device_setting(device_sn), key)
            print(f"Reverted: {reverted}")
        return 0


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--storage", default=str(DEFAULT_STORAGE))
    parser.add_argument("--username", default=None)
    parser.add_argument("--plant-id", default=None)
    parser.add_argument("--device-sn", default=None)
    parser.add_argument("--base-url", default=DEFAULT_API_BASE_URL)
    parser.add_argument(
        "--field",
        choices=sorted(SETTING_FIELDS),
        default="grid_auto_start_charge_soc",
    )
    parser.add_argument("--write", type=float, default=None)
    parser.add_argument("--no-revert", dest="revert", action="store_false")
    parser.add_argument("--yes", action="store_true")
    return parser.parse_args()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_run(_arguments())))
