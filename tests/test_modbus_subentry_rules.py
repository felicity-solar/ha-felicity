"""Offline tests for the Modbus subentry rules (duplicates, role hints, ids).

The dialogs themselves are Home-Assistant flows and need the full HA test
harness; these tests pin the rules that decide what a dialog may accept, so
they run offline and cover the parts a refactoring can break on its own.
"""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

from custom_components.felicity_energy.const import (
    CONF_MODBUS_HOST,
    CONF_MODBUS_PORT,
    CONF_MODBUS_ROLE_HINT,
    CONF_MODBUS_UNIT_ID,
    SUBENTRY_MODBUS_DEVICE,
    SUBENTRY_PLANT,
)
from custom_components.felicity_energy.device_ref import DeviceRef
from custom_components.felicity_energy.modbus_profiles import (
    SIMULATED_TREX_PROFILE,
    VERIFIED_PROFILES,
)
from custom_components.felicity_energy.modbus_provider import FelicityModbusProvider
from custom_components.felicity_energy.modbus_subentry import (
    device_subentries,
    endpoint_label,
    endpoint_taken,
    plant_groups,
    plant_id,
    subentry_field,
)


def _device(
    unit_id: int,
    host: str = "192.168.1.10",
    port: int = 502,
    *,
    subentry_id: str = "",
) -> dict:
    """A device row; the flow builds the same dict before the entry exists."""
    row = {
        "subentry_type": SUBENTRY_MODBUS_DEVICE,
        "data": {
            CONF_MODBUS_HOST: host,
            CONF_MODBUS_PORT: port,
            CONF_MODBUS_UNIT_ID: unit_id,
            CONF_MODBUS_ROLE_HINT: "master",
        },
        "title": f"{host}:{port}#{unit_id}",
        "unique_id": f"modbus|{host}|{port}|unit|{unit_id}",
    }
    if subentry_id:
        row["subentry_id"] = subentry_id
    return row


def _entry(*subentries: dict) -> SimpleNamespace:
    return SimpleNamespace(
        subentries={f"sub{index}": sub for index, sub in enumerate(subentries)}
    )


def test_subentry_field_reads_dicts_and_objects() -> None:
    assert subentry_field(_device(1), "subentry_type") == SUBENTRY_MODBUS_DEVICE
    obj = SimpleNamespace(subentry_type=SUBENTRY_PLANT, data={})
    assert subentry_field(obj, "subentry_type") == SUBENTRY_PLANT
    assert subentry_field(obj, "missing", "fallback") == "fallback"


def test_device_subentries_ignore_plant_rows() -> None:
    plant = {"subentry_type": SUBENTRY_PLANT, "data": {}}
    entry = _entry(plant, _device(1), _device(2))
    assert len(device_subentries(entry)) == 2


def test_duplicate_endpoint_is_rejected_and_other_hosts_are_not() -> None:
    entry = _entry(_device(1))
    assert endpoint_taken(entry, "192.168.1.10", 502, 1) is True
    assert endpoint_taken(entry, "192.168.1.10", 502, 2) is False
    assert endpoint_taken(entry, "192.168.1.11", 502, 1) is False
    assert endpoint_taken(entry, "192.168.1.10", 8899, 1) is False


def test_plant_subentries_never_count_as_device_endpoints() -> None:
    plant = {
        "subentry_type": SUBENTRY_PLANT,
        "data": {CONF_MODBUS_HOST: "192.168.1.10", CONF_MODBUS_PORT: 502},
    }
    assert endpoint_taken(_entry(plant), "192.168.1.10", 502, 1) is False


def test_reconfigure_excludes_its_own_subentry() -> None:
    entry = _entry(_device(1, subentry_id="a"), _device(2, subentry_id="b"))
    # Editing "a" and keeping its endpoint must not collide with itself ...
    assert endpoint_taken(entry, "192.168.1.10", 502, 1, exclude="a") is False
    # ... but taking unit 2 from "b" is still a duplicate.
    assert endpoint_taken(entry, "192.168.1.10", 502, 2, exclude="a") is True


def test_pending_device_rows_are_checked_before_the_entry_exists() -> None:
    # The first dialog has no config entry yet; the flow checks its own list.
    pending = _entry(_device(1))
    assert endpoint_taken(pending, "192.168.1.10", 502, 1) is True


def test_endpoint_label_hides_unit_one_and_shows_the_rest() -> None:
    assert endpoint_label(_device(1)["data"]) == "192.168.1.10:502"
    assert endpoint_label(_device(2)["data"]) == "192.168.1.10:502#2"


def test_plant_groups_merge_case_insensitively_in_first_seen_order() -> None:
    devices = [
        {**_device(1)["data"], "plant_name": "My Home"},
        {**_device(2)["data"], "plant_name": "Garage"},
        {**_device(3)["data"], "plant_name": " my home "},
    ]
    groups = plant_groups(devices)
    assert [name for _key, name, _members in groups] == ["My Home", "Garage"]
    assert [len(members) for _key, _name, members in groups] == [2, 1]


def test_plant_id_is_stable_and_collision_free() -> None:
    assert plant_id("My Home", set()) == "tcp-my-home"
    assert plant_id("  My Home ", set()) == "tcp-my-home"
    assert plant_id("My Home", {"tcp-my-home"}) == "tcp-my-home-2"
    assert plant_id("车间", set()) == "tcp-plant"


def test_verified_profile_registry_stays_public_only() -> None:
    # A simulated sample must never reach the profile registry used in setup.
    assert SIMULATED_TREX_PROFILE.profile_id not in VERIFIED_PROFILES


def test_role_hint_alone_never_enables_writes() -> None:
    profile = replace(SIMULATED_TREX_PROFILE, verified=False, supports_writes=False)
    provider = FelicityModbusProvider(
        SimpleNamespace(),
        SimpleNamespace(data={}, options={}),
        allow_simulated_profiles=True,
    )
    provider._profile_for = lambda ref: profile  # type: ignore[method-assign]
    ref = DeviceRef(
        plant_id="P1",
        device_key="sub-a",
        hub_name=None,
        unit_id=1,
        profile=profile.profile_id,
        device_sn=None,
        host="192.168.1.10",
        port=502,
    )
    # The subentry stores role_hint="master", but capabilities come from the
    # profile, so no control entities will be created for this device.
    assert provider.capabilities_for(ref).supports_writes is False
