"""Entity tests for the opt-in control path (number/select)."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.felicity_energy.api_cloud import (
    DemoFelicityApiClient,
    FelicityApiError,
)
from custom_components.felicity_energy.const import (
    AUTH_MODE_DEMO,
    CONF_AUTH_MODE,
    CONF_ENABLE_CONTROLS,
    DOMAIN,
    NUMBER_BATTERY_MAX_CHARGED_CURRENT,
    NUMBER_BATTERY_MAX_DISCHARGE_CURRENT,
    NUMBER_GEN_AUTO_EXIT_CHARGE_SOC,
    NUMBER_GEN_AUTO_START_CHARGE_SOC,
    NUMBER_GRID_AUTO_EXIT_CHARGE_SOC,
    NUMBER_GRID_AUTO_START_CHARGE_SOC,
    SELECT_OPERATED_MODE,
)
from custom_components.felicity_energy.open_api import (
    DeviceRole,
    SettingParams,
    SettingRange,
)

NUMBER_KEYS = (
    NUMBER_GRID_AUTO_START_CHARGE_SOC,
    NUMBER_GRID_AUTO_EXIT_CHARGE_SOC,
    NUMBER_GEN_AUTO_START_CHARGE_SOC,
    NUMBER_GEN_AUTO_EXIT_CHARGE_SOC,
    NUMBER_BATTERY_MAX_CHARGED_CURRENT,
    NUMBER_BATTERY_MAX_DISCHARGE_CURRENT,
)


async def _setup_entry(hass, *, controls: bool | None = True) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Felicity Test",
        data={CONF_AUTH_MODE: AUTH_MODE_DEMO},
        options={} if controls is None else {CONF_ENABLE_CONTROLS: controls},
        version=5,
        subentries_data=[
            {
                "subentry_type": "plant",
                "data": {
                    "plant_id": "demo",
                    "plant_name": "Felicity Demo",
                    "device_sn": "DEMO-FELICITY-0001",
                },
                "title": "Felicity Demo",
                "unique_id": "demo",
            }
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _subentry_id(entry: MockConfigEntry) -> str:
    return next(iter(entry.subentries))


def _entity_id(
    hass, entry: MockConfigEntry, platform: str, unique_suffix: str
) -> str | None:
    registry = er.async_get(hass)
    return registry.async_get_entity_id(
        platform, DOMAIN, f"{_subentry_id(entry)}_{unique_suffix}"
    )


async def _fire_read_back(hass) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=31))
    await hass.async_block_till_done()


@pytest.mark.asyncio
async def test_controls_are_absent_without_the_option(hass) -> None:
    """An update must not turn a read-only installation into a writer."""
    entry = await _setup_entry(hass, controls=False)
    registry = er.async_get(hass)

    platforms = {
        item.domain
        for item in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    assert "number" not in platforms
    assert "select" not in platforms


@pytest.mark.asyncio
async def test_controls_exist_and_show_the_reported_values(hass) -> None:
    entry = await _setup_entry(hass, controls=True)

    for key in NUMBER_KEYS:
        entity_id = _entity_id(hass, entry, "number", f"number_{key}")
        assert entity_id is not None, key
    select_id = _entity_id(hass, entry, "select", "select_operated_mode")
    assert select_id is not None

    assert hass.states.get(select_id).state == "Zero Export To CT"
    start = hass.states.get(
        _entity_id(hass, entry, "number", f"number_{NUMBER_GRID_AUTO_START_CHARGE_SOC}")
    )
    assert float(start.state) == 20.0


@pytest.mark.asyncio
async def test_select_writes_the_mode_and_reads_it_back(hass) -> None:
    entry = await _setup_entry(hass, controls=True)
    client = entry.runtime_data.client
    assert isinstance(client, DemoFelicityApiClient)
    client.async_write_device_setting = AsyncMock(
        wraps=client.async_write_device_setting
    )
    select_id = _entity_id(hass, entry, "select", "select_operated_mode")
    assert select_id is not None

    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": select_id, "option": "Selling First"},
        blocking=True,
    )

    client.async_write_device_setting.assert_awaited_once_with(
        "DEMO-FELICITY-0001", {"operatedMode": 0}
    )
    # No optimistic value: the entity keeps showing what the device reported.
    assert hass.states.get(select_id).state == "Zero Export To CT"

    await _fire_read_back(hass)
    assert hass.states.get(select_id).state == "Selling First"


@pytest.mark.asyncio
async def test_number_writes_only_the_changed_field(hass) -> None:
    entry = await _setup_entry(hass, controls=True)
    client = entry.runtime_data.client
    client.async_write_device_setting = AsyncMock(
        wraps=client.async_write_device_setting
    )
    entity_id = _entity_id(
        hass, entry, "number", f"number_{NUMBER_GRID_AUTO_START_CHARGE_SOC}"
    )
    assert entity_id is not None

    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": entity_id, "value": 45},
        blocking=True,
    )

    client.async_write_device_setting.assert_awaited_once_with(
        "DEMO-FELICITY-0001", {"gridAutoStartChargeSoc": 45}
    )
    assert float(hass.states.get(entity_id).state) == 20.0

    await _fire_read_back(hass)
    assert float(hass.states.get(entity_id).state) == 45.0


@pytest.mark.asyncio
async def test_slave_device_refuses_the_write(hass) -> None:
    entry = await _setup_entry(hass, controls=True)
    client = entry.runtime_data.client
    client.async_get_device_role = AsyncMock(return_value=DeviceRole.SLAVE)
    client.async_write_device_setting = AsyncMock()
    entity_id = _entity_id(
        hass, entry, "number", f"number_{NUMBER_GRID_AUTO_EXIT_CHARGE_SOC}"
    )
    assert entity_id is not None

    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "number",
            "set_value",
            {"entity_id": entity_id, "value": 60},
            blocking=True,
        )

    client.async_write_device_setting.assert_not_awaited()


@pytest.mark.asyncio
async def test_out_of_range_value_is_refused_locally(hass) -> None:
    """The cloud accepts out-of-range values; the entity must not send them."""
    entry = await _setup_entry(hass, controls=True)
    client = entry.runtime_data.client
    client.async_write_device_setting = AsyncMock()
    client.async_get_device_setting_params = AsyncMock(
        return_value=SettingParams(
            ranges={"batteryMaxChargedCurrent": SettingRange(0.0, 40.0)}
        )
    )
    # Setup already cached the (empty) demo answer; force a fresh read.
    entry.runtime_data.writes._params.clear()
    entity_id = _entity_id(
        hass, entry, "number", f"number_{NUMBER_BATTERY_MAX_CHARGED_CURRENT}"
    )
    assert entity_id is not None

    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "number",
            "set_value",
            {"entity_id": entity_id, "value": 45},
            blocking=True,
        )

    client.async_write_device_setting.assert_not_awaited()


@pytest.mark.asyncio
async def test_third_write_within_a_minute_is_refused(hass) -> None:
    entry = await _setup_entry(hass, controls=True)
    entity_id = _entity_id(
        hass, entry, "number", f"number_{NUMBER_GRID_AUTO_START_CHARGE_SOC}"
    )
    assert entity_id is not None

    for value in (30, 40):
        await hass.services.async_call(
            "number",
            "set_value",
            {"entity_id": entity_id, "value": value},
            blocking=True,
        )

    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "number",
            "set_value",
            {"entity_id": entity_id, "value": 50},
            blocking=True,
        )


@pytest.mark.asyncio
async def test_unknown_mode_label_is_not_written(hass) -> None:
    entry = await _setup_entry(hass, controls=True)
    client = entry.runtime_data.client
    client.async_write_device_setting = AsyncMock()
    select_id = _entity_id(hass, entry, "select", "select_operated_mode")
    assert select_id is not None

    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": select_id, "option": "Eco"},
            blocking=True,
        )

    client.async_write_device_setting.assert_not_awaited()


@pytest.mark.asyncio
async def test_select_key_is_stable() -> None:
    assert SELECT_OPERATED_MODE == "operated_mode"


@pytest.mark.asyncio
async def test_number_bounds_follow_the_model_ranges(hass) -> None:
    """The params endpoint sets the slider bounds, not the hard-coded table."""
    with patch.object(
        DemoFelicityApiClient,
        "async_get_device_setting_params",
        new=AsyncMock(
            return_value=SettingParams(
                ranges={"batteryMaxChargedCurrent": SettingRange(1.0, 200.0)}
            )
        ),
    ):
        entry = await _setup_entry(hass, controls=True)
        entity_id = _entity_id(
            hass, entry, "number", f"number_{NUMBER_BATTERY_MAX_CHARGED_CURRENT}"
        )
        assert entity_id is not None
        state = hass.states.get(entity_id)

    assert state.attributes["min"] == 1.0
    assert state.attributes["max"] == 200.0


@pytest.mark.asyncio
async def test_unknown_family_reports_an_issue_and_skips_only_the_select(hass) -> None:
    """A new model must reach the customer, not get a guessed label set."""
    original = DemoFelicityApiClient.async_get_snapshot

    async def _snapshot(self, **kwargs):
        snapshot = await original(self, **kwargs)
        return replace(snapshot, device_model="X-NEW-9000")

    with patch.object(DemoFelicityApiClient, "async_get_snapshot", new=_snapshot):
        entry = await _setup_entry(hass, controls=True)

    subentry_id = _subentry_id(entry)
    assert _entity_id(hass, entry, "select", "select_operated_mode") is None
    assert (
        _entity_id(hass, entry, "number", f"number_{NUMBER_GRID_AUTO_START_CHARGE_SOC}")
        is not None
    )

    issue = ir.async_get(hass).async_get_issue(
        DOMAIN, f"unknown_device_family_{subentry_id}"
    )
    assert issue is not None
    assert issue.translation_key == "unknown_device_family"
    assert issue.translation_placeholders == {
        "model": "X-NEW-9000",
        "device_sn": "DEMO-FELICITY-0001",
    }

    # The diagnostic sensor stays factual: raw code instead of a wrong label.
    sensor_id = er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{subentry_id}_{SELECT_OPERATED_MODE}"
    )
    assert sensor_id is not None
    state = hass.states.get(sensor_id)
    assert state.state == "2"
    assert state.attributes["options"] == ["2"]


@pytest.mark.asyncio
async def test_device_params_supply_the_mode_labels(hass) -> None:
    """The device answer beats the family profile when it has labels."""
    labels = {
        0: "Selling First",
        1: "Zero Export To Grid Port",
        2: "Zero Export To CT",
        4: "Selling First To CT",
        9: "Generator Mode",
    }
    with patch.object(
        DemoFelicityApiClient,
        "async_get_device_setting_params",
        new=AsyncMock(return_value=SettingParams(mode_labels=labels)),
    ):
        entry = await _setup_entry(hass, controls=True)
        select_id = _entity_id(hass, entry, "select", "select_operated_mode")
        assert select_id is not None
        state = hass.states.get(select_id)

    assert state.state == "Zero Export To CT"
    assert state.attributes["options"] == list(labels.values())


@pytest.mark.asyncio
async def test_options_reload_adds_and_removes_the_controls(hass) -> None:
    entry = await _setup_entry(hass, controls=False)
    assert _entity_id(hass, entry, "select", "select_operated_mode") is None

    hass.config_entries.async_update_entry(entry, options={CONF_ENABLE_CONTROLS: True})
    await hass.async_block_till_done()
    select_id = _entity_id(hass, entry, "select", "select_operated_mode")
    assert select_id is not None
    assert hass.states.get(select_id) is not None

    hass.config_entries.async_update_entry(entry, options={CONF_ENABLE_CONTROLS: False})
    await hass.async_block_till_done()
    assert _entity_id(hass, entry, "select", "select_operated_mode") is None
    assert hass.states.get(select_id) is None


@pytest.mark.asyncio
async def test_issue_disappears_when_the_device_reports_labels(hass) -> None:
    original = DemoFelicityApiClient.async_get_snapshot

    async def _unknown(self, **kwargs):
        snapshot = await original(self, **kwargs)
        return replace(snapshot, device_model="X-NEW-9000")

    with patch.object(DemoFelicityApiClient, "async_get_snapshot", new=_unknown):
        entry = await _setup_entry(hass, controls=True)

    issue_id = f"unknown_device_family_{_subentry_id(entry)}"
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is not None

    labels = {0: "Selling First", 2: "Zero Export To CT"}
    with (
        patch.object(DemoFelicityApiClient, "async_get_snapshot", new=_unknown),
        patch.object(
            DemoFelicityApiClient,
            "async_get_device_setting_params",
            new=AsyncMock(return_value=SettingParams(mode_labels=labels)),
        ),
    ):
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()

    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None
    assert _entity_id(hass, entry, "select", "select_operated_mode") is not None


@pytest.mark.asyncio
async def test_throttle_is_shared_between_entities_of_one_device(hass) -> None:
    entry = await _setup_entry(hass, controls=True)
    start_id = _entity_id(
        hass, entry, "number", f"number_{NUMBER_GRID_AUTO_START_CHARGE_SOC}"
    )
    exit_id = _entity_id(
        hass, entry, "number", f"number_{NUMBER_GRID_AUTO_EXIT_CHARGE_SOC}"
    )
    assert start_id is not None and exit_id is not None

    await hass.services.async_call(
        "number", "set_value", {"entity_id": start_id, "value": 30}, blocking=True
    )
    await hass.services.async_call(
        "number", "set_value", {"entity_id": exit_id, "value": 90}, blocking=True
    )

    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "number", "set_value", {"entity_id": start_id, "value": 40}, blocking=True
        )


@pytest.mark.asyncio
async def test_unreadable_params_keep_the_documented_bounds(hass) -> None:
    with patch.object(
        DemoFelicityApiClient,
        "async_get_device_setting_params",
        new=AsyncMock(side_effect=FelicityApiError("no data")),
    ):
        entry = await _setup_entry(hass, controls=True)
        entity_id = _entity_id(
            hass, entry, "number", f"number_{NUMBER_BATTERY_MAX_CHARGED_CURRENT}"
        )
        assert entity_id is not None
        state = hass.states.get(entity_id)

    assert state.attributes["min"] == 0.0
    assert state.attributes["max"] == 55.0


@pytest.mark.asyncio
async def test_controls_are_on_without_an_option(hass) -> None:
    """A fresh or migrated entry without the option gets the controls."""
    entry = await _setup_entry(hass, controls=None)
    assert _entity_id(hass, entry, "select", "select_operated_mode") is not None
    assert (
        _entity_id(hass, entry, "number", f"number_{NUMBER_GRID_AUTO_START_CHARGE_SOC}")
        is not None
    )
