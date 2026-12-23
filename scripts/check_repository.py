"""Validate repository metadata and translations.

Used by both the CI workflow and the PR review workflow so that the review
bot reports the same checks that decide whether CI is green.
"""

import argparse
import json
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _keys(value: object) -> set[str]:
    if isinstance(value, dict):
        result: set[str] = set()
        for key, child in value.items():
            result.add(key)
            result.update(_keys(child))
        return result
    if isinstance(value, list):
        result = set()
        for child in value:
            result.update(_keys(child))
        return result
    return set()


def main(root: Path = ROOT, expected_version: str | None = None) -> None:
    component = root / "custom_components/felicity_energy"

    manifest = json.loads((component / "manifest.json").read_text(encoding="utf-8"))
    const_source = (component / "const.py").read_text(encoding="utf-8")
    const_version = re.search(r'^VERSION:\s*Final\s*=\s*"([^"]+)"', const_source, re.M)
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))

    versions = {
        "manifest.json": manifest["version"],
        "const.py": const_version.group(1) if const_version else None,
        "pyproject.toml": project["project"]["version"],
    }
    if expected_version is not None:
        versions["tag"] = expected_version
    print("Versions:", versions)
    if len(set(versions.values())) != 1 or None in versions.values():
        raise SystemExit(f"Version mismatch: {versions}")

    json.loads((root / "hacs.json").read_text(encoding="utf-8"))

    strings = json.loads((component / "strings.json").read_text(encoding="utf-8"))
    en = json.loads((component / "translations/en.json").read_text(encoding="utf-8"))
    de = json.loads((component / "translations/de.json").read_text(encoding="utf-8"))
    if strings != en:
        raise SystemExit("translations/en.json must match strings.json")

    missing = _keys(strings) - _keys(de)
    if missing:
        raise SystemExit(f"translations/de.json is missing keys: {sorted(missing)}")

    print("Metadata and translations are consistent.")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=ROOT,
        help="repository root to validate (default: parent of this script)",
    )
    parser.add_argument(
        "--expected-version",
        default=None,
        help="also require the versions to match this value (e.g. the tag)",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = _parse_args()
    main(args.root, args.expected_version)
