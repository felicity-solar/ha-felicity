"""Tests for hub resolution and the disabled future-unit path (P2/P6)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import homeassistant.components.modbus as modbus_component
import pytest

from custom_components.felicity_energy.device_ref import DeviceRef
from custom_components.felicity_energy.modbus_hub_adapter import ModbusHubUnit
from custom_components.felicity_energy.modbus_link import (
    ModbusHubMissingError,
    ModbusUnitConfigurationError,
    acquire_unit,
    clear_cache,
    supports_async_get_unit,
)


def make_ref() -> DeviceRef:
    return DeviceRef(
        plant_id="p1",
        device_key="device-1",
        hub_name="trex_gateway",
        unit_id=4,
        profile="verified_v1",
        device_sn=None,
    )


def test_feature_detection_is_diagnostics_only(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("future API must not be used yet")

    monkeypatch.setattr(modbus_component, "async_get_unit", forbidden, raising=False)
    monkeypatch.setattr(
        modbus_component, "async_get_temporary_unit", forbidden, raising=False
    )
    assert supports_async_get_unit() is True

    calls: list[str] = []
    monkeypatch.setattr(
        modbus_component,
        "get_hub",
        lambda hass, name: calls.append(name) or SimpleNamespace(),
        raising=False,
    )
    unit = acquire_unit(MagicMock(), make_ref())
    assert calls == ["trex_gateway"]
    assert isinstance(unit, ModbusHubUnit)
    clear_cache()


def test_missing_hub_is_a_connection_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(*args: object) -> None:
        raise KeyError("trex_gateway")

    monkeypatch.setattr(modbus_component, "get_hub", missing, raising=False)
    with pytest.raises(ModbusHubMissingError, match="not configured"):
        acquire_unit(MagicMock(), make_ref())


def test_incomplete_ref_is_rejected_before_hub_lookup() -> None:
    ref = DeviceRef("p1", "device-1", None, None, None, None)
    with pytest.raises(ModbusUnitConfigurationError, match="hub_name and unit_id"):
        acquire_unit(MagicMock(), ref)
