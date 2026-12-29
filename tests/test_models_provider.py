"""Tests for the shared data model, DeviceRef and provider dispatch (P1)."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.felicity_energy.api_cloud import (
    DemoFelicityApiClient,
    FelicityApiClient,
)
from custom_components.felicity_energy.api_cloud import (
    FelicitySnapshot as ReexportedSnapshot,
)
from custom_components.felicity_energy.const import (
    AUTH_MODE_DEMO,
    AUTH_MODE_LOGIN,
    AUTH_MODE_MODBUS,
    AUTH_MODES,
    AUTH_MODES_WITH_MODBUS,
    CONF_AUTH_MODE,
)
from custom_components.felicity_energy.device_ref import DeviceRef
from custom_components.felicity_energy.models import (
    FelicityError,
    FelicitySnapshot,
)
from custom_components.felicity_energy.models import FelicitySnapshot as ModelsSnapshot
from custom_components.felicity_energy.provider import (
    CloudProviderAdapter,
    DemoProviderAdapter,
    create_provider,
)


def test_snapshot_reexport_is_the_same_class() -> None:
    assert ReexportedSnapshot is FelicitySnapshot is ModelsSnapshot


def test_has_any_value_unchanged_and_plant_separate() -> None:
    plant_only = FelicitySnapshot(plant_solar_power_w=1200.0)
    assert plant_only.has_any_value is False
    assert plant_only.has_any_plant_value is True

    device_only = FelicitySnapshot(solar_power_w=500.0)
    assert device_only.has_any_value is True
    assert device_only.has_any_plant_value is False

    assert FelicitySnapshot().has_any_value is False


def test_device_ref_is_frozen_and_stable() -> None:
    ref = DeviceRef(
        plant_id="p1",
        device_key="sub1",
        hub_name="hub",
        unit_id=2,
        profile="v1",
        device_sn=None,
    )
    assert ref.device_key == "sub1"
    assert ref.unit_id == 2
    with pytest.raises(FrozenInstanceError):
        ref.plant_id = "other"  # type: ignore[misc]


def test_device_ref_is_modbus_covers_local_tcp_and_cloud() -> None:
    cloud = DeviceRef("p1", "sub1", None, None, None, None)
    assert cloud.is_modbus is False

    # A local TCP device has no hub; it is still a Modbus device.
    local_tcp = DeviceRef(
        "p1",
        "sub1",
        None,
        1,
        "ivgm8k_v1",
        None,
        host="192.168.1.10",
        port=502,
    )
    assert local_tcp.is_modbus is True

    hub = DeviceRef("p1", "sub1", "hub", 1, "ivgm8k_v1", None)
    assert hub.is_modbus is True

    profile_only = DeviceRef("p1", "sub1", None, None, "ivgm8k_v1", None)
    assert profile_only.is_modbus is True


def test_auth_mode_tuples_keep_cloud_validation_strict() -> None:
    assert AUTH_MODE_MODBUS not in AUTH_MODES
    assert AUTH_MODE_MODBUS in AUTH_MODES_WITH_MODBUS
    assert AUTH_MODE_LOGIN in AUTH_MODES
    assert AUTH_MODE_DEMO in AUTH_MODES


def make_entry(auth_mode: str) -> SimpleNamespace:
    return SimpleNamespace(
        data={CONF_AUTH_MODE: auth_mode},
        options={},
    )


def test_create_provider_demo(monkeypatch: pytest.MonkeyPatch) -> None:
    demo = MagicMock(spec=DemoFelicityApiClient)
    demo.async_get_snapshot = AsyncMock(return_value=FelicitySnapshot(source="demo"))
    monkeypatch.setattr(
        "custom_components.felicity_energy.provider.create_api_client",
        lambda *a, **k: demo,
    )
    provider = create_provider(MagicMock(), MagicMock(), make_entry(AUTH_MODE_DEMO))
    assert isinstance(provider, DemoProviderAdapter)
    assert provider.source == "demo"


def test_create_provider_login(monkeypatch: pytest.MonkeyPatch) -> None:
    cloud = MagicMock(spec=FelicityApiClient)
    monkeypatch.setattr(
        "custom_components.felicity_energy.provider.create_api_client",
        lambda *a, **k: cloud,
    )
    provider = create_provider(MagicMock(), MagicMock(), make_entry(AUTH_MODE_LOGIN))
    assert isinstance(provider, CloudProviderAdapter)
    assert provider.source == "cloud"


@pytest.mark.asyncio
async def test_cloud_adapter_delegates_by_ref() -> None:
    ref = DeviceRef("p1", "sub1", "hub", 1, "v1", "SN1")
    snapshot = FelicitySnapshot(solar_power_w=1.0)
    cloud = MagicMock(spec=FelicityApiClient)
    cloud.async_get_snapshot = AsyncMock(return_value=snapshot)
    cloud.async_get_device_energy = AsyncMock(return_value=None)
    adapter = CloudProviderAdapter(cloud)

    assert await adapter.async_get_snapshot(ref) is snapshot
    cloud.async_get_snapshot.assert_awaited_once_with(device_sn="SN1", plant_id="p1")

    caps = adapter.capabilities_for(ref)
    assert caps.needs_time_zone_prime is True
    assert caps.native_energy is None
    assert caps.supports_plant_totals is True


@pytest.mark.asyncio
async def test_demo_adapter_skips_native_energy() -> None:
    ref = DeviceRef("p1", "sub1", None, None, None, None)
    demo = MagicMock(spec=DemoFelicityApiClient)
    demo.async_get_snapshot = AsyncMock(return_value=FelicitySnapshot(source="demo"))
    adapter = DemoProviderAdapter(demo)

    assert await adapter.async_get_device_energy(ref) is None
    caps = adapter.capabilities_for(ref)
    assert caps.needs_time_zone_prime is False
    assert caps.native_energy is False


def test_error_hierarchy_reexport() -> None:
    from custom_components.felicity_energy.api_cloud import (
        FelicityError as ApiError,
    )

    assert ApiError is FelicityError
