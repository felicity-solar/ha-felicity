"""Tests for the automatic Lovelace dashboard."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, call, patch

import pytest
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.felicity_energy.const import (
    AUTH_MODE_DEMO,
    CONF_AUTH_MODE,
    CONF_CREATE_DASHBOARD,
    DOMAIN,
    SENSOR_ALARM,
    SENSOR_PROBLEM,
    SENSOR_WORK_MODE,
    SUBENTRY_MODBUS_DEVICE,
)
from custom_components.felicity_energy.sensor import SENSORS

# Derived from the production definitions so a new sensor fails the test until
# the dashboard shows it.
_ALL_SENSOR_KEYS = tuple(description.key for description in SENSORS)
_DEVICE_ATTRIBUTES = {"last_reported", "source", "device_sn"}


def _cards_of_type(node: object, card_type: str) -> list[dict]:
    """Return every nested card dict of the given type."""
    found: list[dict] = []
    if isinstance(node, dict):
        if node.get("type") == card_type:
            found.append(node)
        for value in node.values():
            found.extend(_cards_of_type(value, card_type))
    elif isinstance(node, list):
        for value in node:
            found.extend(_cards_of_type(value, card_type))
    return found


@pytest.mark.asyncio
async def test_dashboard_shows_every_sensor_and_uses_known_cards(hass) -> None:
    """The showcase dashboard references every sensor except the hidden plant_*."""
    from custom_components.felicity_energy import dashboard

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Felicity Demo",
        data={CONF_AUTH_MODE: AUTH_MODE_DEMO},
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
    subentry_id = next(iter(entry.subentries))

    registry = er.async_get(hass)
    resolved: dict[str, str] = {}
    for key in _ALL_SENSOR_KEYS:
        entity = registry.async_get_or_create(
            "sensor",
            DOMAIN,
            f"{subentry_id}_{key}",
            config_subentry_id=subentry_id,
            config_entry=entry,
            suggested_object_id=f"felicity_demo_{key}",
        )
        resolved[key] = entity.entity_id

    config = dashboard._dashboard_config(hass, entry, entry.subentries[subentry_id])
    blob = json.dumps(config, ensure_ascii=False)

    assert len(_ALL_SENSOR_KEYS) == 40
    assert [view["path"] for view in config["views"]] == [
        "overview",
        "energy",
        "diagnostics",
    ]
    # The default HA language is English in the test environment.
    assert [view["title"] for view in config["views"]] == [
        "Overview",
        "Energy",
        "Diagnostics",
    ]
    overview_grid = next(
        card for card in config["views"][0]["cards"] if card["type"] == "grid"
    )
    assert overview_grid["columns"] == 2
    for key in _ALL_SENSOR_KEYS:
        if key.startswith("plant_"):
            # Customer request 2026-12-17: the Plant tab (sum-of-inverters
            # page) showed wrong grid/SOC values and was removed.
            assert resolved[key] not in blob, key
            continue
        assert resolved[key] in blob, key
        # The fallback id must not leak in once the registry resolves the key.
        assert f"sensor.{DOMAIN}_{key}" not in blob, key

    card_types: set[str] = set()
    row_types: set[str] = set()
    attribute_rows: set[str] = set()
    attribute_entities: dict[str, str] = {}
    attribute_taps: dict[str, object] = {}

    def collect(node: object) -> None:
        if isinstance(node, dict):
            node_type = node.get("type")
            if isinstance(node_type, str):
                if node_type == "attribute":
                    row_types.add(node_type)
                    attribute = str(node.get("attribute"))
                    attribute_rows.add(attribute)
                    attribute_entities[attribute] = str(node.get("entity"))
                    attribute_taps[attribute] = node.get("tap_action")
                else:
                    card_types.add(node_type)
            for value in node.values():
                collect(value)
        elif isinstance(node, list):
            for value in node:
                collect(value)

    collect(config)
    assert card_types <= {
        "tile",
        "grid",
        "history-graph",
        "entities",
        "statistics-graph",
        "custom:felicity-energy-bar-card",
        "markdown",
        "gauge",
        "conditional",
    }
    # The spec asks for gauges and the read-only note explicitly.
    assert {"gauge", "markdown"} <= card_types
    assert row_types == {"attribute"}
    assert attribute_rows == _DEVICE_ATTRIBUTES
    # The static/timestamp attributes are display-only: no tap action, so they
    # cannot open another entity's misleading history any more.
    assert attribute_taps == {key: {"action": "none"} for key in _DEVICE_ATTRIBUTES}
    assert set(attribute_entities.values()) == {resolved[SENSOR_WORK_MODE]}

    device_card = next(
        card
        for card in _cards_of_type(config, "entities")
        if any(row.get("attribute") == "source" for row in card.get("entities", []))
    )
    work_mode_row = device_card["entities"][0]
    assert work_mode_row.get("type") is None
    assert work_mode_row["entity"] == resolved[SENSOR_WORK_MODE]

    # A gauge is only rendered while its value exists: accounts without Open
    # API access leave the diagnostics `unknown`, and an unwrapped gauge would
    # show "Entity is non-numeric" on the dashboard.
    conditionals = [card for card in _cards_of_type(config, "conditional")]
    gauges = _cards_of_type(config, "gauge")
    gauge_conditionals = [c for c in conditionals if c["card"].get("type") == "gauge"]
    assert len(gauges) == len(gauge_conditionals) == 6
    for conditional in gauge_conditionals:
        entity = conditional["card"]["entity"]
        assert conditional["conditions"] == [
            {"condition": "state", "entity": entity, "state_not": "unknown"},
            {"condition": "state", "entity": entity, "state_not": "unavailable"},
        ]

    # When the diagnostics are missing, an explanatory note appears instead of
    # a wall of "Unbekannt".
    notes = [
        c
        for c in conditionals
        if c["card"].get("type") == "markdown"
        and (
            "nicht verfügbar" in c["card"].get("content", "")
            or "Diagnostics unavailable" in c["card"].get("content", "")
        )
    ]
    assert len(notes) == 1
    assert notes[0]["conditions"] == [
        {
            "condition": "state",
            "entity": resolved["collector_sn"],
            "state": "unknown",
        }
    ]

    # Per-view coverage: the overview shows the live values, the energy view
    # the counters, the diagnostic view the Open API sensors.
    def entities_in(view: dict) -> set[str]:
        found: set[str] = set()

        def walk(node: object) -> None:
            if isinstance(node, dict):
                entity = node.get("entity")
                if isinstance(entity, str):
                    found.add(entity)
                for value in node.values():
                    walk(value)
            elif isinstance(node, list):
                for value in node:
                    walk(value)

        walk(view)
        return found

    views = {view["path"]: view for view in config["views"]}
    overview_ids = entities_in(views["overview"])
    energy_ids = entities_in(views["energy"])
    diagnostics_ids = entities_in(views["diagnostics"])

    for key in (
        "solar_generation_power",
        "battery_power",
        "grid_power",
        "battery_soc",
        "home_power",
        SENSOR_ALARM,
        SENSOR_PROBLEM,
        SENSOR_WORK_MODE,
    ):
        assert resolved[key] in overview_ids, key
    for key in (
        "solar_energy",
        "grid_import_energy",
        "grid_export_energy",
        "battery_charge_energy",
        "battery_discharge_energy",
        "home_energy",
    ):
        assert resolved[key] in energy_ids, key
    for key in _ALL_SENSOR_KEYS:
        if key.startswith("plant_"):
            continue
        if key.endswith("_energy"):
            continue
        if key in (
            "solar_generation_power",
            "battery_power",
            "battery_soc",
            "grid_power",
            "home_power",
            SENSOR_ALARM,
            SENSOR_PROBLEM,
            SENSOR_WORK_MODE,
        ):
            continue
        assert resolved[key] in diagnostics_ids, key


@pytest.mark.asyncio
async def test_disabled_option_removes_an_existing_dashboard(hass) -> None:
    """Switching the option off must not leave the dashboard behind."""
    from custom_components.felicity_energy.dashboard import async_create_dashboard

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Felicity Demo",
        data={CONF_AUTH_MODE: AUTH_MODE_DEMO},
        version=5,
        subentries_data=[
            {
                "subentry_type": "plant",
                "data": {"plant_id": "demo", "device_sn": "DEMO-FELICITY-0001"},
                "title": "Felicity Demo",
                "unique_id": "demo",
            }
        ],
        options={CONF_CREATE_DASHBOARD: False},
    )
    entry.add_to_hass(hass)

    with patch(
        "custom_components.felicity_energy.dashboard.async_remove_dashboard",
        new=AsyncMock(),
    ) as remove:
        await async_create_dashboard(hass, entry)

    remove.assert_awaited_once()


@pytest.mark.asyncio
async def test_dashboard_refreshes_when_an_entity_is_renamed(hass) -> None:
    """A real rename changes the entity ID, so the dashboard must follow."""
    from custom_components.felicity_energy.dashboard import async_watch_entity_changes

    await hass.async_start()
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Felicity Demo",
        data={CONF_AUTH_MODE: AUTH_MODE_DEMO},
        version=5,
        subentries_data=[
            {
                "subentry_type": "plant",
                "data": {"plant_id": "demo", "device_sn": "DEMO-FELICITY-0001"},
                "title": "Felicity Demo",
                "unique_id": "demo",
            }
        ],
    )
    entry.add_to_hass(hass)

    registry = er.async_get(hass)
    entity = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{entry.entry_id}_solar_generation_power",
        config_entry=entry,
        suggested_object_id="felicity_demo_solar_generation_power",
    )

    with (
        patch(
            "custom_components.felicity_energy.dashboard._async_register_dashboard",
            new=AsyncMock(),
        ) as register,
        patch(
            "custom_components.felicity_energy.dashboard.asyncio.sleep",
            new=AsyncMock(),
        ),
    ):
        unsub = async_watch_entity_changes(hass, entry)
        registry.async_update_entity(
            entity.entity_id, new_entity_id="sensor.renamed_solar_power"
        )
        await hass.async_block_till_done()
        unsub()

    assert register.await_count == 1


@pytest.mark.asyncio
async def test_disabled_option_is_not_undone_by_a_rename(hass) -> None:
    """With the dashboard option off a rename must not recreate the panel."""
    from custom_components.felicity_energy.dashboard import async_watch_entity_changes

    await hass.async_start()
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Felicity Demo",
        data={CONF_AUTH_MODE: AUTH_MODE_DEMO},
        version=5,
        subentries_data=[
            {
                "subentry_type": "plant",
                "data": {"plant_id": "demo", "device_sn": "DEMO-FELICITY-0001"},
                "title": "Felicity Demo",
                "unique_id": "demo",
            }
        ],
        options={CONF_CREATE_DASHBOARD: False},
    )
    entry.add_to_hass(hass)

    registry = er.async_get(hass)
    entity = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{entry.entry_id}_solar_generation_power",
        config_entry=entry,
        suggested_object_id="felicity_demo_solar_generation_power",
    )

    with (
        patch(
            "custom_components.felicity_energy.dashboard._async_register_dashboard",
            new=AsyncMock(),
        ) as register,
        patch(
            "custom_components.felicity_energy.dashboard.async_remove_dashboard",
            new=AsyncMock(),
        ) as remove,
        patch(
            "custom_components.felicity_energy.dashboard.asyncio.sleep",
            new=AsyncMock(),
        ),
    ):
        unsub = async_watch_entity_changes(hass, entry)
        registry.async_update_entity(
            entity.entity_id, new_entity_id="sensor.renamed_solar_power"
        )
        await hass.async_block_till_done()
        unsub()

    register.assert_not_awaited()
    assert remove.await_count >= 1


@pytest.mark.asyncio
async def test_dashboard_ignores_entities_of_other_entries(hass) -> None:
    """Only changes of this entry's entities may rewrite the dashboard."""
    from custom_components.felicity_energy.dashboard import async_watch_entity_changes

    await hass.async_start()
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Felicity Demo",
        data={CONF_AUTH_MODE: AUTH_MODE_DEMO},
        version=5,
        subentries_data=[
            {
                "subentry_type": "plant",
                "data": {"plant_id": "demo", "device_sn": "DEMO-FELICITY-0001"},
                "title": "Felicity Demo",
                "unique_id": "demo",
            }
        ],
    )
    entry.add_to_hass(hass)

    other = MockConfigEntry(
        domain="other_integration",
        title="Other",
        data={},
    )
    other.add_to_hass(hass)

    registry = er.async_get(hass)
    entity = registry.async_get_or_create(
        "sensor",
        "other_integration",
        "other_sensor",
        config_entry=other,
        suggested_object_id="other_sensor",
    )

    with (
        patch(
            "custom_components.felicity_energy.dashboard.async_create_dashboard",
            new=AsyncMock(),
        ) as create,
        patch(
            "custom_components.felicity_energy.dashboard.asyncio.sleep",
            new=AsyncMock(),
        ),
    ):
        unsub = async_watch_entity_changes(hass, entry)
        registry.async_update_entity(
            entity.entity_id, new_entity_id="sensor.renamed_other"
        )
        await hass.async_block_till_done()
        unsub()

    create.assert_not_awaited()


@pytest.mark.asyncio
async def test_legacy_aggregated_dashboard_is_removed(hass) -> None:
    """The hidden "(all plants)" dashboard is deleted on every refresh."""
    from custom_components.felicity_energy import dashboard
    from custom_components.felicity_energy.dashboard import async_create_dashboard

    await hass.async_start()

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Felicity Account",
        data={CONF_AUTH_MODE: AUTH_MODE_DEMO},
        version=5,
        options={"aggregated_dashboard": True, CONF_CREATE_DASHBOARD: True},
        subentries_data=[
            {
                "subentry_type": "plant",
                "data": {"plant_id": "P1", "device_sn": "SN-1"},
                "title": "Home",
                "unique_id": "P1",
            }
        ],
    )
    entry.add_to_hass(hass)

    with (
        patch(
            "custom_components.felicity_energy.dashboard._async_register_dashboard",
            new=AsyncMock(),
        ) as register,
        patch(
            "custom_components.felicity_energy.dashboard._async_remove_stored_dashboard",
            new=AsyncMock(return_value=True),
        ) as remove,
    ):
        await async_create_dashboard(hass, entry)

    assert register.await_count == 1
    remove.assert_has_awaits([call(hass, dashboard._hub_url_path(entry))])


@pytest.mark.asyncio
async def test_dashboard_shows_the_controls_only_when_present(hass) -> None:
    """The controls view appears with the opt-in entities, never before."""
    from custom_components.felicity_energy import dashboard

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Felicity Demo",
        data={CONF_AUTH_MODE: AUTH_MODE_DEMO},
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
    subentry_id = next(iter(entry.subentries))
    registry = er.async_get(hass)

    created: list[str] = []
    for platform, key in (
        ("select", "select_operated_mode"),
        ("number", "number_grid_auto_start_charge_soc"),
        ("number", "number_battery_max_charged_current"),
    ):
        entity = registry.async_get_or_create(
            platform,
            DOMAIN,
            f"{subentry_id}_{key}",
            config_subentry_id=subentry_id,
            config_entry=entry,
        )
        created.append(entity.entity_id)

    config = dashboard._dashboard_config(hass, entry, entry.subentries[subentry_id])
    paths = [view["path"] for view in config["views"]]

    assert "controls" in paths
    controls = next(view for view in config["views"] if view["path"] == "controls")
    blob = json.dumps(controls, ensure_ascii=False)
    for entity_id in created:
        assert entity_id in blob

    card = next(
        card for card in _cards_of_type(controls, "custom:felicity-controls-card")
    )
    assert card["strings"]["title"] == "Settings"
    assert card["strings"]["failed"] == "Save failed"
    assert card["strings"]["applied"] == "Applied"
    assert card["strings"]["unknown"] == "unknown"
    assert card["labels"]["grid_auto_start_charge_soc"] == ("Grid charging start SOC")


@pytest.mark.asyncio
async def test_dashboard_adds_editable_controls_for_local_tcp(hass) -> None:
    """A local TCP device uses the same editable controls card as cloud mode."""
    from custom_components.felicity_energy import dashboard

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Felicity TCP",
        data={CONF_AUTH_MODE: AUTH_MODE_DEMO},
        subentries_data=[
            {
                "subentry_type": "plant",
                "data": {"plant_id": "P1", "plant_name": "Felicity TCP"},
                "title": "Felicity TCP",
                "unique_id": "P1",
            },
            {
                "subentry_type": SUBENTRY_MODBUS_DEVICE,
                "data": {"plant_id": "P1", "device_key": "tcp-1"},
                "title": "TCP inverter",
                "unique_id": "tcp-1",
            },
        ],
    )
    entry.add_to_hass(hass)
    plant_id = next(
        sub_id
        for sub_id, sub in entry.subentries.items()
        if sub.subentry_type == "plant"
    )
    device_id = next(
        sub_id
        for sub_id, sub in entry.subentries.items()
        if sub.subentry_type == SUBENTRY_MODBUS_DEVICE
    )
    registry = er.async_get(hass)
    resolved: dict[str, str] = {}
    control_keys = (
        ("select", "select_operated_mode"),
        ("number", "number_grid_auto_start_charge_soc"),
        ("number", "number_grid_auto_exit_charge_soc"),
        ("number", "number_gen_auto_start_charge_soc"),
        ("number", "number_gen_auto_exit_charge_soc"),
        ("number", "number_battery_max_charged_current"),
        ("number", "number_battery_max_discharge_current"),
    )
    for platform, suffix in control_keys:
        entity = registry.async_get_or_create(
            platform,
            DOMAIN,
            f"{device_id}_{suffix}",
            config_subentry_id=device_id,
            config_entry=entry,
            suggested_object_id=f"felicity_tcp_{suffix}",
        )
        resolved[suffix] = entity.entity_id

    config = dashboard._dashboard_config(hass, entry, entry.subentries[plant_id])
    paths = [view["path"] for view in config["views"]]

    assert paths.count("controls") == 1
    controls = next(view for view in config["views"] if view["path"] == "controls")
    blob = json.dumps(controls, ensure_ascii=False)
    for entity_id in resolved.values():
        assert entity_id in blob
    assert "custom:felicity-controls-card" in blob
    card = next(
        card for card in _cards_of_type(controls, "custom:felicity-controls-card")
    )
    assert card["device_key"] == device_id
    assert card["strings"]["save"] == "Save"
    assert card["labels"]["operated_mode"] == "Operating mode"
    assert "read-only" not in blob


class _FakeStorage:
    def __init__(self) -> None:
        self.saved: dict | None = None

    async def async_save(self, config: dict) -> None:
        self.saved = config

    async def async_delete(self) -> None:
        self.saved = None


class _FakeCollection:
    """Minimal DashboardsCollection double that fires like the real listener."""

    def __init__(self, lovelace) -> None:
        self.data: dict[str, dict] = {}
        self.lovelace = lovelace
        self.created: list[dict] = []
        self.updated: list[tuple[str, dict]] = []
        self.deleted: list[dict] = []

    async def async_create_item(self, payload: dict) -> dict:
        item = {"id": "dash-1", **payload}
        self.data[item["id"]] = item
        self.lovelace.dashboards[payload["url_path"]] = _FakeStorage()
        self.created.append(item)
        return item

    async def async_update_item(self, item_id: str, changes: dict) -> dict:
        self.data[item_id].update(changes)
        self.updated.append((item_id, changes))
        return self.data[item_id]

    async def async_delete_item(self, item_id: str) -> dict:
        item = self.data.pop(item_id)
        self.lovelace.dashboards.pop(item["url_path"], None)
        self.deleted.append(item)
        return item


def test_dashboards_collection_is_read_from_the_websocket_handlers() -> None:
    """The collection is what persists lovelace_dashboards."""
    from types import SimpleNamespace

    from custom_components.felicity_energy import dashboard

    class DashboardsCollection:
        pass

    collection = DashboardsCollection()

    class Wrapper:
        storage_collection = collection

        def list_handler(self) -> None:
            pass

    wrapper = Wrapper()
    hass = SimpleNamespace(
        data={
            "websocket_api": {"lovelace/dashboards/list": (wrapper.list_handler, None)}
        }
    )

    assert dashboard._dashboards_collection(hass) is collection  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_register_creates_a_persisted_dashboard() -> None:
    """A new dashboard must land in the collection, not only in memory."""
    from types import SimpleNamespace

    from custom_components.felicity_energy import dashboard

    lovelace = SimpleNamespace(dashboards={})
    collection = _FakeCollection(lovelace)
    item = {
        "title": "Felicity Demo",
        "url_path": "felicity_energy-demo",
        "icon": "mdi:solar-power-variant",
        "show_in_sidebar": True,
        "require_admin": False,
    }
    config = {"views": [{"path": "overview"}]}

    await dashboard._async_ensure_stored_dashboard(lovelace, collection, item, config)

    assert collection.created == [
        {
            "id": "dash-1",
            **{
                key: item[key]
                for key in ("title", "icon", "show_in_sidebar", "require_admin")
            },
            "url_path": "felicity_energy-demo",
        }
    ]
    assert lovelace.dashboards["felicity_energy-demo"].saved == config


@pytest.mark.asyncio
async def test_existing_dashboard_is_updated_and_not_duplicated() -> None:
    from types import SimpleNamespace

    from custom_components.felicity_energy import dashboard

    lovelace = SimpleNamespace(dashboards={"felicity_energy-demo": _FakeStorage()})
    collection = _FakeCollection(lovelace)
    collection.data["dash-1"] = {
        "id": "dash-1",
        "url_path": "felicity_energy-demo",
        "title": "Alt",
        "icon": "mdi:old",
        "show_in_sidebar": True,
    }
    item = {
        "title": "Neu",
        "url_path": "felicity_energy-demo",
        "icon": "mdi:new",
        "show_in_sidebar": True,
        "require_admin": False,
    }

    await dashboard._async_ensure_stored_dashboard(
        lovelace, collection, item, {"views": []}
    )

    assert collection.created == []
    assert collection.updated == [("dash-1", {"title": "Neu", "icon": "mdi:new"})]
    assert lovelace.dashboards["felicity_energy-demo"].saved == {"views": []}


@pytest.mark.asyncio
async def test_removal_deletes_the_stored_dashboard() -> None:
    from types import SimpleNamespace

    from custom_components.felicity_energy import dashboard

    lovelace = SimpleNamespace(dashboards={"felicity_energy-demo": _FakeStorage()})
    collection = _FakeCollection(lovelace)
    collection.data["dash-1"] = {
        "id": "dash-1",
        "url_path": "felicity_energy-demo",
        "title": "Demo",
    }
    hass = SimpleNamespace(data={"websocket_api": {}})

    with patch.object(dashboard, "_dashboards_collection", return_value=collection):
        assert await dashboard._async_remove_stored_dashboard(
            hass, "felicity_energy-demo"
        )

    assert [item["id"] for item in collection.deleted] == ["dash-1"]
    assert "felicity_energy-demo" not in lovelace.dashboards


def test_dashboard_copy_follows_the_ha_language(hass) -> None:
    """The generated dashboard speaks the language of the HA UI."""
    from custom_components.felicity_energy import dashboard

    hass.config.language = "de"
    assert dashboard._texts(hass)["overview"] == "Übersicht"
    assert dashboard._texts(hass)["controls"] == "Steuerung"

    hass.config.language = "en"
    assert dashboard._texts(hass)["overview"] == "Overview"
    assert dashboard._texts(hass)["controls"] == "Controls"


def test_controls_card_url_is_cache_busted_on_content_change(tmp_path) -> None:
    """A changed card must get a new JS URL so the browser drops its cache."""
    from custom_components.felicity_energy import _card_cache_key
    from custom_components.felicity_energy.const import VERSION

    card = tmp_path / "felicity-controls-card.js"
    card.write_text("first version", encoding="utf-8")
    first = _card_cache_key(card)
    card.write_text("second version", encoding="utf-8")
    second = _card_cache_key(card)

    assert first.startswith(f"{VERSION}-")
    assert first != second


def test_controls_card_javascript_parses() -> None:
    """A syntax error would make Lovelace show only 'Configuration error'."""
    import shutil
    import subprocess
    from pathlib import Path

    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js not installed")
    card = (
        Path(__file__).resolve().parents[1]
        / "custom_components"
        / "felicity_energy"
        / "frontend"
        / "felicity-controls-card.js"
    )
    result = subprocess.run(
        [node, "--check", str(card)], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr


def test_energy_bar_card_javascript_parses() -> None:
    """The custom energy bar card must parse before Home Assistant loads it."""
    import shutil
    import subprocess
    from pathlib import Path

    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js not installed")
    card = (
        Path(__file__).resolve().parents[1]
        / "custom_components"
        / "felicity_energy"
        / "frontend"
        / "felicity-energy-bar-card.js"
    )
    result = subprocess.run(
        [node, "--check", str(card)], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr


def test_energy_charts_use_matching_day_and_month_entities() -> None:
    """The daily chart uses day counters; the monthly chart uses month counters."""
    from custom_components.felicity_energy import dashboard
    from custom_components.felicity_energy.const import (
        DAY_ENERGY_SENSORS,
        MONTH_ENERGY_SENSORS,
    )

    view = dashboard._energy_view(
        lambda key: f"sensor.{DOMAIN}_{key}", dashboard._TEXTS["en"]
    )
    daily, monthly = _cards_of_type(view, "custom:felicity-energy-bar-card")
    # The card shows the live counter for the current period, so the charts
    # do not wait for the recorder to compile the hourly statistics.
    assert daily["period"] == "day"
    assert daily["periods"] == 7
    assert [row["entity"] for row in daily["entities"]] == [
        f"sensor.{DOMAIN}_{key}" for key in DAY_ENERGY_SENSORS
    ]
    assert monthly["period"] == "month"
    assert monthly["periods"] == 12
    assert [row["entity"] for row in monthly["entities"]] == [
        f"sensor.{DOMAIN}_{key}" for key in MONTH_ENERGY_SENSORS
    ]


def test_config_flow_javascript_parses() -> None:
    """The custom setup dialog must parse before Home Assistant loads it."""
    import shutil
    import subprocess
    from pathlib import Path

    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js not installed")
    script = (
        Path(__file__).resolve().parents[1]
        / "custom_components"
        / "felicity_energy"
        / "frontend"
        / "felicity-config-flow.js"
    )
    result = subprocess.run(
        [node, "--check", str(script)], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
