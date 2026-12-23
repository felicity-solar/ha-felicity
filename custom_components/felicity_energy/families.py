"""Device-family profiles for model-dependent settings.

The vendor export lists different meanings for ``operatedMode`` per model
family (T-REX/IVGM: Selling/Zero Export; IVEM/…: General/Backup/Eco/Gen).
A profile is added only after the customer confirmed its labels — guessing a
label would set a different strategy on the device. Unknown families keep the
model-independent entities and surface a repair issue instead.

The numeric ranges are not part of a profile: they come from
``deviceSetting/params`` per type/subtype.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from .open_api import OPERATED_MODE_LABELS


@dataclass(frozen=True, slots=True)
class DeviceFamily:
    """One model family with confirmed label sets."""

    key: str
    label: str
    model_prefixes: tuple[str, ...]
    mode_labels: Mapping[int, str]

    def matches(self, model: str | None) -> bool:
        """Match on the model string; empty or unknown strings never match."""
        text = (model or "").strip().upper()
        if not text:
            return False
        return any(text.startswith(prefix) for prefix in self.model_prefixes)


# Confirmed for the test devices (IVGM) and the T-REX family; the labels are
# the customer's mapping specification of 2026-11-10.
TREX_IVGM: Final = DeviceFamily(
    key="trex_ivgm",
    label="T-REX / IVGM",
    model_prefixes=("T-REX", "IVGM"),
    mode_labels=OPERATED_MODE_LABELS,
)

# Order matters only when prefixes overlap; they do not today.
FAMILIES: Final[tuple[DeviceFamily, ...]] = (TREX_IVGM,)


def resolve_device_family(model: str | None) -> DeviceFamily | None:
    """Return the confirmed profile for a model string, or None."""
    for family in FAMILIES:
        if family.matches(model):
            return family
    return None


__all__ = [
    "FAMILIES",
    "TREX_IVGM",
    "DeviceFamily",
    "resolve_device_family",
]
