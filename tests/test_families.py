"""Tests for the device-family profiles."""

from __future__ import annotations

from custom_components.felicity_energy.families import (
    FAMILIES,
    TREX_IVGM,
    resolve_device_family,
)


def test_trex_and_ivgm_resolve_to_the_confirmed_profile() -> None:
    assert resolve_device_family("T-REX-50K") is TREX_IVGM
    assert resolve_device_family("IVGM20KLP3G1") is TREX_IVGM
    assert resolve_device_family("ivgm20klp3g1") is TREX_IVGM


def test_other_families_stay_unknown_until_confirmed() -> None:
    """A wrong label would set a different strategy, so guessing is banned."""
    for model in ("IVEM10K", "IVBM-5K", "IVPM", "IVCM", "IVAM", "IVPS", "IVPA"):
        assert resolve_device_family(model) is None


def test_missing_or_garbage_model_is_unknown() -> None:
    assert resolve_device_family(None) is None
    assert resolve_device_family("") is None
    assert resolve_device_family("   ") is None
    assert resolve_device_family("Felicity Hybrid") is None


def test_every_family_has_prefixes_and_labels() -> None:
    for family in FAMILIES:
        assert family.model_prefixes
        assert family.mode_labels
        assert family.mode_labels.keys() <= {0, 1, 2, 3, 4}
