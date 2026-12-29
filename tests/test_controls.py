"""Unit tests for the write rules (customer rules of 2026-11-13)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pytest

from custom_components.felicity_energy.api_cloud import (
    FelicityApiError,
    FelicityAuthError,
    FelicityConnectionError,
)
from custom_components.felicity_energy.controls import (
    DeviceWriteController,
    WriteRejected,
    WriteThrottled,
)
from custom_components.felicity_energy.device_ref import DeviceRef
from custom_components.felicity_energy.open_api import (
    OPERATED_MODE_LABELS,
    DeviceRole,
    DeviceSetting,
    SettingParams,
    SettingRange,
)


class Clock:
    """Deterministic monotonic clock."""

    def __init__(self, value: float = 1000.0) -> None:
        self.value = value

    def __call__(self) -> float:
        return self.value


class FakeClient:
    """Records writes and answers role and range queries."""

    def __init__(
        self,
        *,
        role: DeviceRole | None = DeviceRole.MASTER,
        settings: SettingParams | None = None,
        params_error: Exception | None = None,
        setting: DeviceSetting | None = None,
        setting_error: Exception | None = None,
    ) -> None:
        self.role = role
        self.settings = settings or SettingParams()
        self.params_error = params_error
        self.setting = setting or DeviceSetting(
            device_sn="SN1",
            operated_mode=2,
            grid_auto_start_charge_soc=20.0,
            grid_auto_exit_charge_soc=80.0,
            gen_auto_start_charge_soc=30.0,
            gen_auto_exit_charge_soc=90.0,
            battery_max_charged_current=40.0,
            battery_max_discharge_current=45.0,
        )
        self.setting_error = setting_error
        self.writes: list[tuple[str, dict[str, Any]]] = []
        self.role_calls = 0
        self.params_calls = 0
        self.read_calls = 0

    async def async_write_device_setting(
        self, device_sn: str, content: Mapping[str, Any]
    ) -> None:
        self.writes.append((device_sn, dict(content)))

    async def async_get_device_setting(self, device_sn: str) -> DeviceSetting:
        self.read_calls += 1
        if self.setting_error is not None:
            raise self.setting_error
        return self.setting

    async def async_get_device_role(
        self, plant_id: str, device_sn: str
    ) -> DeviceRole | None:
        self.role_calls += 1
        return self.role

    async def async_get_device_type_codes(
        self, plant_id: str, device_sn: str
    ) -> tuple[str | None, str | None]:
        return "82", "12898"

    async def async_get_device_setting_params(
        self, type_code: str, sub_type_code: str
    ) -> SettingParams:
        self.params_calls += 1
        if self.params_error is not None:
            raise self.params_error
        return self.settings


def _controller(client: FakeClient, clock: Clock) -> DeviceWriteController:
    return DeviceWriteController(client, time_source=clock)


@pytest.mark.asyncio
async def test_write_sends_only_the_changed_field() -> None:
    client = FakeClient()
    controller = _controller(client, Clock())

    await controller.async_write_number(
        "grid_auto_start_charge_soc",
        45,
        plant_id="P1",
        device_sn="SN1",
    )

    assert client.writes == [("SN1", {"gridAutoStartChargeSoc": 45})]


@pytest.mark.asyncio
async def test_third_write_within_a_minute_is_rejected() -> None:
    client = FakeClient()
    clock = Clock()
    controller = _controller(client, clock)

    for value in (30, 40):
        await controller.async_write_number(
            "grid_auto_start_charge_soc", value, plant_id="P1", device_sn="SN1"
        )

    with pytest.raises(WriteThrottled):
        await controller.async_write_number(
            "grid_auto_start_charge_soc", 50, plant_id="P1", device_sn="SN1"
        )
    assert len(client.writes) == 2

    clock.value += 61
    await controller.async_write_number(
        "grid_auto_start_charge_soc", 50, plant_id="P1", device_sn="SN1"
    )
    assert len(client.writes) == 3


@pytest.mark.asyncio
async def test_throttle_is_per_device() -> None:
    client = FakeClient()
    controller = _controller(client, Clock())

    for value in (30, 40):
        await controller.async_write_number(
            "grid_auto_start_charge_soc", value, plant_id="P1", device_sn="SN1"
        )
    await controller.async_write_number(
        "grid_auto_start_charge_soc", 30, plant_id="P1", device_sn="SN2"
    )

    assert len(client.writes) == 3


@pytest.mark.asyncio
async def test_slave_is_never_written() -> None:
    client = FakeClient(role=DeviceRole.SLAVE)
    controller = _controller(client, Clock())

    with pytest.raises(WriteRejected):
        await controller.async_write_number(
            "grid_auto_start_charge_soc", 30, plant_id="P1", device_sn="SN1"
        )
    assert client.writes == []


@pytest.mark.asyncio
async def test_unknown_role_is_never_written() -> None:
    client = FakeClient(role=None)
    controller = _controller(client, Clock())

    with pytest.raises(WriteRejected):
        await controller.async_write_mode(2, plant_id="P1", device_sn="SN1")
    assert client.writes == []


@pytest.mark.asyncio
@pytest.mark.parametrize("role", [DeviceRole.MASTER, DeviceRole.STANDALONE])
async def test_master_and_standalone_are_written(role: DeviceRole) -> None:
    client = FakeClient(role=role)
    controller = _controller(client, Clock())

    await controller.async_write_mode(1, plant_id="P1", device_sn="SN1")

    assert client.writes == [("SN1", {"operatedMode": 1})]


@pytest.mark.asyncio
async def test_params_range_wins_over_the_documented_fallback() -> None:
    client = FakeClient(
        settings=SettingParams(ranges={"gridAutoStartChargeSoc": SettingRange(10, 90)})
    )
    controller = _controller(client, Clock())

    with pytest.raises(WriteRejected):
        await controller.async_write_number(
            "grid_auto_start_charge_soc",
            95,
            plant_id="P1",
            device_sn="SN1",
        )
    assert client.writes == []


@pytest.mark.asyncio
async def test_documented_fallback_range_applies_without_params() -> None:
    client = FakeClient()
    controller = _controller(client, Clock())

    await controller.async_write_number(
        "grid_auto_exit_charge_soc", 100, plant_id="P1", device_sn="SN1"
    )
    with pytest.raises(WriteRejected):
        await controller.async_write_number(
            "grid_auto_exit_charge_soc", 4, plant_id="P1", device_sn="SN1"
        )

    assert client.writes == [("SN1", {"gridAutoExitChargeSoc": 100})]


@pytest.mark.asyncio
async def test_params_error_falls_back_instead_of_blocking() -> None:
    client = FakeClient(params_error=FelicityApiError("not available"))
    controller = _controller(client, Clock())

    await controller.async_write_number(
        "battery_max_charged_current",
        50,
        plant_id="P1",
        device_sn="SN1",
    )

    assert client.writes == [("SN1", {"batteryMaxChargedCurrent": 50})]


@pytest.mark.asyncio
async def test_role_is_cached_between_writes() -> None:
    client = FakeClient()
    controller = _controller(client, Clock())

    for value in (30, 40):
        await controller.async_write_number(
            "grid_auto_start_charge_soc", value, plant_id="P1", device_sn="SN1"
        )

    assert client.role_calls == 1


@pytest.mark.asyncio
async def test_mode_must_be_a_documented_code() -> None:
    client = FakeClient()
    controller = _controller(client, Clock())

    with pytest.raises(WriteRejected):
        await controller.async_write_mode(3, plant_id="P1", device_sn="SN1")

    assert client.writes == []


@pytest.mark.asyncio
async def test_expired_token_is_not_swallowed() -> None:
    """A reauth must still happen; only endpoint errors fall back to ranges."""
    client = FakeClient(params_error=FelicityAuthError("token expired"))
    controller = _controller(client, Clock())

    with pytest.raises(FelicityAuthError):
        await controller.async_write_number(
            "battery_max_charged_current",
            50,
            plant_id="P1",
            device_sn="SN1",
        )

    assert client.writes == []


@pytest.mark.asyncio
async def test_write_reads_first_and_skips_an_unchanged_value() -> None:
    """Customer answer 4.2: read first; a no-op must not consume a slot."""
    client = FakeClient()
    controller = _controller(client, Clock())

    await controller.async_write_number(
        "grid_auto_start_charge_soc", 20, plant_id="P1", device_sn="SN1"
    )

    assert client.read_calls == 1
    assert client.writes == []
    # Both remaining slots are still available.
    for value in (30, 40):
        await controller.async_write_number(
            "grid_auto_start_charge_soc", value, plant_id="P1", device_sn="SN1"
        )
    assert len(client.writes) == 2


@pytest.mark.asyncio
async def test_unchanged_mode_is_not_written() -> None:
    client = FakeClient()
    controller = _controller(client, Clock())

    await controller.async_write_mode(2, plant_id="P1", device_sn="SN1")

    assert client.writes == []


@pytest.mark.asyncio
async def test_expired_token_on_the_pre_read_propagates() -> None:
    """The reauth must still happen before a write is attempted."""
    client = FakeClient(setting_error=FelicityAuthError("token expired"))
    controller = _controller(client, Clock())

    with pytest.raises(FelicityAuthError):
        await controller.async_write_number(
            "grid_auto_start_charge_soc", 30, plant_id="P1", device_sn="SN1"
        )

    assert client.writes == []


@pytest.mark.asyncio
async def test_unreadable_setting_aborts_the_write() -> None:
    """Read-first is a safety rule: no read, no write."""
    client = FakeClient(setting_error=FelicityConnectionError("timeout"))
    controller = _controller(client, Clock())

    with pytest.raises(WriteRejected):
        await controller.async_write_number(
            "grid_auto_start_charge_soc", 30, plant_id="P1", device_sn="SN1"
        )

    assert client.writes == []


@pytest.mark.asyncio
async def test_batch_write_aborts_when_the_current_values_are_unreadable() -> None:
    client = FakeClient(setting_error=FelicityConnectionError("timeout"))
    controller = _controller(client, Clock())

    with pytest.raises(WriteRejected):
        await controller.async_write_settings(
            {"grid_auto_start_charge_soc": 30}, plant_id="P1", device_sn="SN1"
        )

    assert client.writes == []


@pytest.mark.asyncio
async def test_batch_write_sends_all_changed_fields_in_one_request() -> None:
    client = FakeClient()
    controller = _controller(client, Clock())

    result = await controller.async_write_settings(
        {
            "operated_mode": 1,
            "grid_auto_start_charge_soc": 30,
            "battery_max_charged_current": 45,
            "gen_auto_exit_charge_soc": 90,  # unchanged
        },
        plant_id="P1",
        device_sn="SN1",
    )

    assert client.writes == [
        (
            "SN1",
            {
                "operatedMode": 1,
                "gridAutoStartChargeSoc": 30,
                "batteryMaxChargedCurrent": 45,
            },
        )
    ]
    assert result == {
        "changed": [
            "battery_max_charged_current",
            "grid_auto_start_charge_soc",
            "operated_mode",
        ],
        "skipped": ["gen_auto_exit_charge_soc"],
    }


@pytest.mark.asyncio
async def test_batch_write_with_only_unchanged_values_sends_nothing() -> None:
    client = FakeClient()
    controller = _controller(client, Clock())

    result = await controller.async_write_settings(
        {"operated_mode": 2, "grid_auto_start_charge_soc": 20},
        plant_id="P1",
        device_sn="SN1",
    )

    assert client.writes == []
    assert result == {
        "changed": [],
        "skipped": ["grid_auto_start_charge_soc", "operated_mode"],
    }


@pytest.mark.asyncio
async def test_batch_write_resolves_mode_labels() -> None:
    client = FakeClient(settings=SettingParams(mode_labels=dict(OPERATED_MODE_LABELS)))
    controller = _controller(client, Clock())

    await controller.async_write_settings(
        {"operated_mode": "Selling First"},
        plant_id="P1",
        device_sn="SN1",
    )

    assert client.writes == [("SN1", {"operatedMode": 0})]


@pytest.mark.asyncio
async def test_batch_write_validates_every_field_before_sending() -> None:
    client = FakeClient()
    controller = _controller(client, Clock())

    with pytest.raises(WriteRejected):
        await controller.async_write_settings(
            {"grid_auto_start_charge_soc": 30, "battery_max_charged_current": 99},
            plant_id="P1",
            device_sn="SN1",
        )

    assert client.writes == []


@pytest.mark.asyncio
async def test_batch_write_uses_one_rate_limit_slot() -> None:
    client = FakeClient()
    controller = _controller(client, Clock())

    await controller.async_write_settings(
        {"grid_auto_start_charge_soc": 30, "battery_max_charged_current": 45},
        plant_id="P1",
        device_sn="SN1",
    )
    await controller.async_write_settings(
        {"grid_auto_start_charge_soc": 40, "battery_max_charged_current": 46},
        plant_id="P1",
        device_sn="SN1",
    )

    with pytest.raises(WriteThrottled):
        await controller.async_write_settings(
            {"grid_auto_start_charge_soc": 50},
            plant_id="P1",
            device_sn="SN1",
        )
    assert len(client.writes) == 2


@pytest.mark.asyncio
async def test_batch_write_rejects_a_generator_stop_below_start() -> None:
    client = FakeClient()
    controller = _controller(client, Clock())

    with pytest.raises(WriteRejected):
        await controller.async_write_settings(
            {
                "gen_auto_start_charge_soc": 95,
                "gen_auto_exit_charge_soc": 80,
            },
            plant_id="P1",
            device_sn="SN1",
        )

    assert client.writes == []


@pytest.mark.asyncio
async def test_batch_write_rejects_a_grid_stop_below_start() -> None:
    client = FakeClient()
    controller = _controller(client, Clock())

    with pytest.raises(WriteRejected):
        await controller.async_write_settings(
            {
                "grid_auto_start_charge_soc": 90,
                "grid_auto_exit_charge_soc": 80,
            },
            plant_id="P1",
            device_sn="SN1",
        )

    assert client.writes == []


@pytest.mark.asyncio
async def test_single_write_rejects_a_stop_below_the_reported_start() -> None:
    client = FakeClient(
        setting=DeviceSetting(
            device_sn="SN1",
            gen_auto_start_charge_soc=95.0,
            gen_auto_exit_charge_soc=100.0,
        )
    )
    controller = _controller(client, Clock())

    with pytest.raises(WriteRejected):
        await controller.async_write_number(
            "gen_auto_exit_charge_soc", 80, plant_id="P1", device_sn="SN1"
        )

    assert client.writes == []


@pytest.mark.asyncio
async def test_single_write_allows_a_stop_above_the_reported_start() -> None:
    client = FakeClient(
        setting=DeviceSetting(
            device_sn="SN1",
            gen_auto_start_charge_soc=30.0,
            gen_auto_exit_charge_soc=90.0,
        )
    )
    controller = _controller(client, Clock())

    await controller.async_write_number(
        "gen_auto_exit_charge_soc", 80, plant_id="P1", device_sn="SN1"
    )

    assert client.writes == [("SN1", {"genAutoExitChargeSoc": 80})]


class FakeRefRouter:
    """Minimal RefWriteRouter for one profile-backed device."""

    def __init__(self) -> None:
        self.written: list[tuple[str, str, object]] = []

    def supports_writes(self, ref: DeviceRef) -> bool:
        return ref.profile == "ivgm8k_v1"

    def settings_for(self, ref: DeviceRef) -> SettingParams:
        return SettingParams(
            ranges={
                "gridAutoStartChargeSoc": SettingRange(min_value=0, max_value=100),
            }
        )

    async def async_encode(self, ref: DeviceRef, key: str, value: object) -> object:
        return value

    async def async_read_current(self, ref: DeviceRef, key: str) -> object:
        return 0

    async def async_write_raw(self, ref: DeviceRef, key: str, raw: object) -> None:
        self.written.append((ref.device_key, key, raw))


@pytest.mark.asyncio
async def test_local_tcp_ref_without_hub_uses_the_modbus_router() -> None:
    """A local TCP device has no hub_name and still writes via its profile."""
    router = FakeRefRouter()
    controller = DeviceWriteController(
        FakeClient(), modbus_router=router, time_source=Clock()
    )
    ref = DeviceRef(
        plant_id="P1",
        device_key="tcp-sub",
        hub_name=None,
        unit_id=1,
        profile="ivgm8k_v1",
        device_sn=None,
        host="192.168.1.10",
        port=502,
    )

    assert controller.supports_writes_for(ref) is True
    settings = controller.settings_for_ref(ref)
    assert settings.ranges["gridAutoStartChargeSoc"].max_value == 100

    await controller.async_write_number_for("grid_auto_start_charge_soc", 45, ref=ref)
    assert router.written == [("tcp-sub", "grid_auto_start_charge_soc", 45)]

    cloud = DeviceRef("P1", "cloud-sub", None, None, None, None)
    assert controller.supports_writes_for(cloud) is False
    assert controller.settings_for_ref(cloud).ranges == {}
