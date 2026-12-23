"""Tests for scripts/check_repository.py."""

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "check_repository.py"


def _load_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_repository", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _strings() -> dict[str, object]:
    return {"config": {"step": {"user": {"title": "Login"}}}}


def _write_repo(root: Path) -> None:
    component = root / "custom_components/felicity_energy"
    (component / "translations").mkdir(parents=True)

    (component / "manifest.json").write_text(
        json.dumps({"version": "1.2.3"}), encoding="utf-8"
    )
    (component / "const.py").write_text('VERSION: Final = "1.2.3"\n', encoding="utf-8")
    (root / "pyproject.toml").write_text(
        '[project]\nname = "x"\nversion = "1.2.3"\n', encoding="utf-8"
    )
    (root / "hacs.json").write_text("{}", encoding="utf-8")

    strings = _strings()
    (component / "strings.json").write_text(json.dumps(strings), encoding="utf-8")
    (component / "translations" / "en.json").write_text(
        json.dumps(strings), encoding="utf-8"
    )
    (component / "translations" / "de.json").write_text(
        json.dumps(strings), encoding="utf-8"
    )


def test_consistent_repository_passes(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    module = _load_module()
    _write_repo(tmp_path)

    module.main(tmp_path)

    assert "Metadata and translations are consistent." in capsys.readouterr().out


def test_version_mismatch_fails(tmp_path: Path) -> None:
    module = _load_module()
    _write_repo(tmp_path)
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "x"\nversion = "9.9.9"\n', encoding="utf-8"
    )

    with pytest.raises(SystemExit, match="Version mismatch"):
        module.main(tmp_path)


def test_english_translation_must_match_strings(tmp_path: Path) -> None:
    module = _load_module()
    _write_repo(tmp_path)
    en = tmp_path / "custom_components/felicity_energy/translations/en.json"
    en.write_text(json.dumps({"config": {"step": {}}}), encoding="utf-8")

    with pytest.raises(SystemExit, match=r"must match strings\.json"):
        module.main(tmp_path)


def test_german_translation_must_cover_all_keys(tmp_path: Path) -> None:
    module = _load_module()
    _write_repo(tmp_path)
    de = tmp_path / "custom_components/felicity_energy/translations/de.json"
    de.write_text(json.dumps({"config": {}}), encoding="utf-8")

    with pytest.raises(SystemExit, match="missing keys"):
        module.main(tmp_path)


def test_missing_const_version_fails(tmp_path: Path) -> None:
    module = _load_module()
    _write_repo(tmp_path)
    const = tmp_path / "custom_components/felicity_energy/const.py"
    const.write_text("VERSION = 1\n", encoding="utf-8")

    with pytest.raises(SystemExit, match="Version mismatch"):
        module.main(tmp_path)


def test_invalid_hacs_json_fails(tmp_path: Path) -> None:
    module = _load_module()
    _write_repo(tmp_path)
    (tmp_path / "hacs.json").write_text("not json", encoding="utf-8")

    with pytest.raises(json.JSONDecodeError):
        module.main(tmp_path)


def test_missing_german_translation_file_fails(tmp_path: Path) -> None:
    module = _load_module()
    _write_repo(tmp_path)
    (tmp_path / "custom_components/felicity_energy/translations/de.json").unlink()

    with pytest.raises(FileNotFoundError):
        module.main(tmp_path)


def test_extra_german_keys_are_allowed(tmp_path: Path) -> None:
    module = _load_module()
    _write_repo(tmp_path)
    de = tmp_path / "custom_components/felicity_energy/translations/de.json"
    data = {"config": {"step": {"user": {"title": "Login", "extra": "Zusatz"}}}}
    de.write_text(json.dumps(data), encoding="utf-8")

    module.main(tmp_path)


def test_nested_keys_in_lists_are_checked(tmp_path: Path) -> None:
    module = _load_module()
    _write_repo(tmp_path)
    strings = {"config": {"options": [{"label": "A"}, {"value": "B"}]}}
    component = tmp_path / "custom_components/felicity_energy"
    (component / "strings.json").write_text(json.dumps(strings), encoding="utf-8")
    (component / "translations/en.json").write_text(
        json.dumps(strings), encoding="utf-8"
    )
    (component / "translations/de.json").write_text(
        json.dumps({"config": {"options": [{"label": "A"}]}}), encoding="utf-8"
    )

    with pytest.raises(SystemExit, match="missing keys"):
        module.main(tmp_path)


def test_expected_version_mismatch_fails(tmp_path) -> None:
    """A tag that does not match the metadata must abort the release."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _write_repo(repo)

    with pytest.raises(SystemExit):
        _load_module().main(repo, "9.9.9")


def test_expected_version_match_passes(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _write_repo(repo)

    _load_module().main(repo, "1.2.3")
