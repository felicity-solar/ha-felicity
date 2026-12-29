"""Stable reference to one device across all data sources.

A ``DeviceRef`` is built from a config subentry and passed to the provider and
write controller.  ``device_key`` (the device subentry id) is the single stable
anchor for coordinators, entity unique ids, write throttling and energy
storage.  The role is deliberately absent: it must come from a verified
profile or identity register, never from a user-supplied hint.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class DeviceRef:
    """Immutable handle identifying one inverter."""

    plant_id: str
    device_key: str  # device subentry id
    hub_name: str | None
    unit_id: int | None
    profile: str | None
    device_sn: str | None  # optional, diagnostic only
    host: str | None = None  # optional, diagnostic / future migration only
    port: int | None = None
    device_type: int | None = None  # verified 0xF800 register value
    device_sub_type: int | None = None  # verified 0xF801 register value

    @property
    def is_modbus(self) -> bool:
        """True for a register-backed device (local TCP or a YAML hub).

        Cloud/demo references carry neither a unit id, a hub nor a profile, so
        the presence of any of those marks the Modbus write rules as applying.
        A local TCP device has no ``hub_name`` and is still Modbus.
        """
        return (
            self.unit_id is not None
            or self.hub_name is not None
            or self.profile is not None
        )
