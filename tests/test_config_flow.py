"""Tests for the Felicity Energy account/plant config flow."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.felicity_energy.api_cloud import (
    FelicityApiError,
    FelicityAuthError,
    FelicityClientUpgradeRequired,
    FelicityConnectionError,
    FelicityNoDataError,
    LoginResult,
    PlantCandidate,
)
from custom_components.felicity_energy.config_flow import (
    _async_plant_candidates,
    _async_validate_plants,
)
from custom_components.felicity_energy.const import (
    AUTH_MODE_DEMO,
    AUTH_MODE_LOGIN,
    CONF_ACCESS_TOKEN,
    CONF_API_BASE_URL,
    CONF_AUTH_MODE,
    CONF_CREATE_DASHBOARD,
    CONF_ENABLE_CONTROLS,
    CONF_OPEN_API_BASE_URL,
    CONF_OPEN_API_DATA_BASE_URL,
    CONF_PASSWORD,
    CONF_REFRESH_TOKEN,
    CONF_SCAN_INTERVAL,
    CONF_SERVER,
    CONF_USERNAME,
    DOMAIN,
    EU_API_BASE_URL,
    EU_OPEN_API_BASE_URL,
    SERVER_EUROPE,
    SERVER_INTERNATIONAL,
    SUBENTRY_PLANT,
    account_fingerprint,
)

LOGIN_INPUT = {
    CONF_USERNAME: "test@example.com",
    CONF_PASSWORD: "password123",
}

LOGIN_RESULT = LoginResult(
    access_token="access-token",
    refresh_token="refresh-token",
    token_expires_at=1234567890,
    ref_token_expires_at=1234567890,
)


async def _submit_login(
    hass, result, server: str = SERVER_INTERNATIONAL, **credentials: str
):
    """Submit the combined user form (node + mode + credentials)."""
    assert result["step_id"] == "user", result["step_id"]
    return await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            **LOGIN_INPUT,
            **credentials,
            CONF_AUTH_MODE: AUTH_MODE_LOGIN,
            CONF_SERVER: server,
        },
    )


def _plants() -> list[PlantCandidate]:
    return [
        PlantCandidate(
            plant_id="P1",
            plant_name="Home",
            device_sn="SN-1",
            device_model="T-REX-50K",
        ),
        PlantCandidate(
            plant_id="P2",
            plant_name="Shop",
            device_sn="SN-2",
            device_model="IVGM",
        ),
    ]


def test_subentry_flow_translations_expose_the_ha_labels() -> None:
    """HA labels the add-plant button and menu item from these keys."""
    import json
    from pathlib import Path

    component = (
        Path(__file__).resolve().parent.parent / "custom_components" / "felicity_energy"
    )
    for name in (
        "strings.json",
        "translations/en.json",
        "translations/de.json",
        "translations/zh-Hans.json",
    ):
        data = json.loads((component / name).read_text(encoding="utf-8"))
        plant = data["config_subentries"]["plant"]
        assert plant["entry_type"], name
        assert plant["initiate_flow"]["user"], name


@pytest.mark.asyncio
async def test_demo_entry_has_a_demo_plant(hass) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_AUTH_MODE: AUTH_MODE_DEMO}
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_AUTH_MODE: AUTH_MODE_DEMO}
    subentries = list(result["result"].subentries.values())
    assert len(subentries) == 1
    assert subentries[0].subentry_type == SUBENTRY_PLANT
    assert subentries[0].data["plant_id"] == "demo"


@pytest.mark.asyncio
async def test_login_creates_one_subentry_per_selected_plant(hass) -> None:
    with (
        patch(
            "custom_components.felicity_energy.config_flow.async_login",
            new=AsyncMock(return_value=LOGIN_RESULT),
        ),
        patch(
            "custom_components.felicity_energy.config_flow._async_plant_candidates",
            new=AsyncMock(return_value=_plants()),
        ),
        patch(
            "custom_components.felicity_energy.config_flow._async_validate_plants",
            new=AsyncMock(return_value=None),
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await _submit_login(hass, result)
        assert result["step_id"] == "plants"

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"plants": ["P1", "P2"]}
        )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    assert entry.data[CONF_ACCESS_TOKEN] == "access-token"
    assert "aggregated_dashboard" not in entry.options
    assert entry.unique_id == account_fingerprint(
        AUTH_MODE_LOGIN, {**LOGIN_INPUT, CONF_AUTH_MODE: AUTH_MODE_LOGIN}
    )
    subentries = {sub.data["plant_id"]: sub for sub in entry.subentries.values()}
    assert set(subentries) == {"P1", "P2"}
    assert subentries["P1"].data["device_sn"] == "SN-1"
    assert subentries["P2"].title == "Shop"


@pytest.mark.asyncio
async def test_a_second_entry_for_the_same_account_aborts_after_the_login(hass) -> None:
    """Customer report 2026-12-14: the old text said "inverter" and came too late."""
    existing = MockConfigEntry(
        domain=DOMAIN,
        title="Felicity Account",
        data={
            CONF_AUTH_MODE: AUTH_MODE_LOGIN,
            CONF_USERNAME: LOGIN_INPUT[CONF_USERNAME],
            CONF_ACCESS_TOKEN: "token",
        },
        version=5,
        unique_id=account_fingerprint(
            AUTH_MODE_LOGIN, {**LOGIN_INPUT, CONF_AUTH_MODE: AUTH_MODE_LOGIN}
        ),
    )
    existing.add_to_hass(hass)

    candidates = AsyncMock(return_value=_plants())
    with (
        patch(
            "custom_components.felicity_energy.config_flow.async_login",
            new=AsyncMock(return_value=LOGIN_RESULT),
        ),
        patch(
            "custom_components.felicity_energy.config_flow._async_plant_candidates",
            new=candidates,
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await _submit_login(hass, result)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    # The plant list is never fetched: the duplicate is caught at the login.
    candidates.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_single_plant_skips_the_selection_dialog(hass) -> None:
    """One plant is taken automatically and the entry is created directly."""
    only = [_plants()[0]]
    with (
        patch(
            "custom_components.felicity_energy.config_flow.async_login",
            new=AsyncMock(return_value=LOGIN_RESULT),
        ),
        patch(
            "custom_components.felicity_energy.config_flow._async_plant_candidates",
            new=AsyncMock(return_value=only),
        ),
        patch(
            "custom_components.felicity_energy.config_flow._async_validate_plants",
            new=AsyncMock(return_value=None),
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await _submit_login(hass, result)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    subentries = {sub.data["plant_id"]: sub for sub in entry.subentries.values()}
    assert set(subentries) == {"P1"}
    assert subentries["P1"].title == "Home"


@pytest.mark.asyncio
async def test_account_without_plants_aborts(hass) -> None:
    with (
        patch(
            "custom_components.felicity_energy.config_flow.async_login",
            new=AsyncMock(return_value=LOGIN_RESULT),
        ),
        patch(
            "custom_components.felicity_energy.config_flow._async_plant_candidates",
            new=AsyncMock(return_value=[]),
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await _submit_login(hass, result)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_plants"


@pytest.mark.asyncio
async def test_empty_plant_selection_is_rejected(hass) -> None:
    with (
        patch(
            "custom_components.felicity_energy.config_flow.async_login",
            new=AsyncMock(return_value=LOGIN_RESULT),
        ),
        patch(
            "custom_components.felicity_energy.config_flow._async_plant_candidates",
            new=AsyncMock(return_value=_plants()),
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await _submit_login(hass, result)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"plants": []}
        )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "plants"
    assert result["errors"] == {"base": "no_plants_selected"}


@pytest.mark.asyncio
async def test_rejected_credentials_show_invalid_auth(hass) -> None:
    with (
        patch(
            "custom_components.felicity_energy.config_flow.async_login",
            new=AsyncMock(side_effect=FelicityAuthError("Wrong password")),
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await _submit_login(hass, result)

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}


@pytest.mark.asyncio
async def test_reauth_keeps_the_plants(hass) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Felicity Test",
        data={
            CONF_AUTH_MODE: AUTH_MODE_LOGIN,
            CONF_USERNAME: LOGIN_INPUT[CONF_USERNAME],
            CONF_ACCESS_TOKEN: "old-token",
            CONF_REFRESH_TOKEN: "old-refresh",
        },
        version=5,
        unique_id=account_fingerprint(
            AUTH_MODE_LOGIN, {**LOGIN_INPUT, CONF_AUTH_MODE: AUTH_MODE_LOGIN}
        ),
        subentries_data=[
            {
                "subentry_type": SUBENTRY_PLANT,
                "data": {"plant_id": "P1", "device_sn": "SN-1"},
                "title": "Home",
                "unique_id": "P1",
            }
        ],
    )
    entry.add_to_hass(hass)

    with patch(
        "custom_components.felicity_energy.config_flow.async_login",
        new=AsyncMock(return_value=LOGIN_RESULT),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={
                "source": config_entries.SOURCE_REAUTH,
                "entry_id": entry.entry_id,
            },
            data=entry.data,
        )
        assert result["step_id"] == "reauth_confirm"
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
        assert result["step_id"] == "login"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], LOGIN_INPUT
        )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_ACCESS_TOKEN] == "access-token"
    assert next(iter(entry.subentries.values())).data["plant_id"] == "P1"


@pytest.mark.asyncio
async def test_reconfigure_rejects_a_different_account(hass) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Felicity Test",
        data={
            CONF_AUTH_MODE: AUTH_MODE_LOGIN,
            CONF_USERNAME: LOGIN_INPUT[CONF_USERNAME],
            CONF_ACCESS_TOKEN: "old-token",
        },
        version=5,
        unique_id=account_fingerprint(
            AUTH_MODE_LOGIN, {**LOGIN_INPUT, CONF_AUTH_MODE: AUTH_MODE_LOGIN}
        ),
        subentries_data=[
            {
                "subentry_type": SUBENTRY_PLANT,
                "data": {"plant_id": "P1", "device_sn": "SN-1"},
                "title": "Home",
                "unique_id": "P1",
            }
        ],
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={
            "source": config_entries.SOURCE_RECONFIGURE,
            "entry_id": entry.entry_id,
        },
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_USERNAME: "other@example.com", CONF_PASSWORD: "x"},
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "account_change_not_supported"


@pytest.mark.asyncio
async def test_login_uses_the_selected_europe_node(hass) -> None:
    """The node picked before the login decides the hosts of every request."""
    login = AsyncMock(return_value=LOGIN_RESULT)
    with (
        patch("custom_components.felicity_energy.config_flow.async_login", new=login),
        patch(
            "custom_components.felicity_energy.config_flow._async_plant_candidates",
            new=AsyncMock(return_value=_plants()),
        ),
        patch(
            "custom_components.felicity_energy.config_flow._async_validate_plants",
            new=AsyncMock(return_value=None),
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_AUTH_MODE: AUTH_MODE_LOGIN}
        )
        result = await _submit_login(hass, result, SERVER_EUROPE)
        assert result["step_id"] == "plants"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"plants": ["P1"]}
        )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    assert entry.data[CONF_SERVER] == SERVER_EUROPE
    assert entry.data[CONF_API_BASE_URL] == EU_API_BASE_URL
    assert entry.data[CONF_OPEN_API_BASE_URL] == EU_OPEN_API_BASE_URL
    assert entry.data[CONF_OPEN_API_DATA_BASE_URL] == EU_API_BASE_URL
    assert entry.unique_id == account_fingerprint(
        AUTH_MODE_LOGIN,
        {
            **LOGIN_INPUT,
            CONF_AUTH_MODE: AUTH_MODE_LOGIN,
            CONF_SERVER: SERVER_EUROPE,
        },
    )
    assert login.await_args.kwargs["open_api_base_url"] == EU_OPEN_API_BASE_URL


@pytest.mark.asyncio
async def test_login_defaults_to_the_international_node(hass) -> None:
    """A payload without a node keeps the previous, international behaviour."""
    login = AsyncMock(return_value=LOGIN_RESULT)
    with (
        patch("custom_components.felicity_energy.config_flow.async_login", new=login),
        patch(
            "custom_components.felicity_energy.config_flow._async_plant_candidates",
            new=AsyncMock(return_value=_plants()),
        ),
        patch(
            "custom_components.felicity_energy.config_flow._async_validate_plants",
            new=AsyncMock(return_value=None),
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await _submit_login(hass, result)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"plants": ["P1"]}
        )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    assert entry.data[CONF_SERVER] == SERVER_INTERNATIONAL
    assert entry.data[CONF_API_BASE_URL] == "https://shine-api.felicitysolar.com"
    assert entry.data[CONF_OPEN_API_BASE_URL] == "https://open-api.felicitysolar.com"
    assert login.await_args.kwargs["open_api_base_url"] == (
        "https://open-api.felicitysolar.com"
    )


@pytest.mark.asyncio
async def test_reauth_keeps_the_entry_node(hass) -> None:
    """A re-login cannot move the account to another node."""
    europe_data = {
        CONF_AUTH_MODE: AUTH_MODE_LOGIN,
        CONF_SERVER: SERVER_EUROPE,
        CONF_API_BASE_URL: EU_API_BASE_URL,
        CONF_OPEN_API_BASE_URL: EU_OPEN_API_BASE_URL,
        CONF_OPEN_API_DATA_BASE_URL: EU_API_BASE_URL,
        CONF_USERNAME: LOGIN_INPUT[CONF_USERNAME],
        CONF_ACCESS_TOKEN: "old-token",
        CONF_REFRESH_TOKEN: "old-refresh",
    }
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Felicity Test",
        data=europe_data,
        version=5,
        unique_id=account_fingerprint(AUTH_MODE_LOGIN, europe_data),
        subentries_data=[
            {
                "subentry_type": SUBENTRY_PLANT,
                "data": {"plant_id": "P1", "device_sn": "SN-1"},
                "title": "Home",
                "unique_id": "P1",
            }
        ],
    )
    entry.add_to_hass(hass)

    login = AsyncMock(return_value=LOGIN_RESULT)
    with patch("custom_components.felicity_energy.config_flow.async_login", new=login):
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={
                "source": config_entries.SOURCE_REAUTH,
                "entry_id": entry.entry_id,
            },
            data=entry.data,
        )
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
        # A re-login never asks for the node: the entry keeps its own one.
        assert result["step_id"] == "login"
        assert CONF_SERVER not in result["data_schema"].schema
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], LOGIN_INPUT
        )

    assert result["type"] is FlowResultType.ABORT
    assert entry.data[CONF_SERVER] == SERVER_EUROPE
    assert entry.data[CONF_API_BASE_URL] == EU_API_BASE_URL
    assert login.await_args.kwargs["open_api_base_url"] == EU_OPEN_API_BASE_URL


@pytest.mark.asyncio
async def test_subentry_flow_aborts_for_demo_entries(hass) -> None:
    """A demo entry must not try to list plants: that used to be an HTTP 500."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Felicity Energy (Demo)",
        data={CONF_AUTH_MODE: AUTH_MODE_DEMO},
        version=5,
        subentries_data=[
            {
                "subentry_type": SUBENTRY_PLANT,
                "data": {"plant_id": "demo", "device_sn": "DEMO"},
                "title": "Felicity Demo",
                "unique_id": "demo",
            }
        ],
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_PLANT),
        context={"source": config_entries.SOURCE_USER},
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "demo_not_supported"


@pytest.mark.asyncio
async def test_subentry_flow_reports_a_dead_account(hass) -> None:
    """An unreachable account shows a form error instead of a server error."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Felicity Test",
        data={
            CONF_AUTH_MODE: AUTH_MODE_LOGIN,
            CONF_USERNAME: LOGIN_INPUT[CONF_USERNAME],
            CONF_ACCESS_TOKEN: "token",
        },
        version=5,
        unique_id=account_fingerprint(
            AUTH_MODE_LOGIN, {**LOGIN_INPUT, CONF_AUTH_MODE: AUTH_MODE_LOGIN}
        ),
    )
    entry.add_to_hass(hass)

    with patch(
        "custom_components.felicity_energy.config_flow._async_plant_candidates",
        new=AsyncMock(side_effect=FelicityConnectionError("cloud unreachable")),
    ):
        result = await hass.config_entries.subentries.async_init(
            (entry.entry_id, SUBENTRY_PLANT),
            context={"source": config_entries.SOURCE_USER},
        )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


@pytest.mark.asyncio
async def test_one_dialog_holds_node_mode_and_credentials(hass) -> None:
    """Node, login method and credentials share a single form (2026-12-08)."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )

    assert result["step_id"] == "user"
    assert set(result["data_schema"].schema) == {
        vol.Required(CONF_SERVER),
        vol.Required(CONF_AUTH_MODE),
        vol.Optional(CONF_USERNAME),
        vol.Optional(CONF_PASSWORD),
    }


@pytest.mark.asyncio
async def test_demo_mode_ignores_the_credentials(hass) -> None:
    """Demo is chosen in the same form; the fields stay optional there."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_AUTH_MODE: AUTH_MODE_DEMO}
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_AUTH_MODE: AUTH_MODE_DEMO}


@pytest.mark.asyncio
async def test_empty_credentials_are_marked_on_the_field(hass) -> None:
    """The merged form cannot rely on vol.Required for account mode."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_AUTH_MODE: AUTH_MODE_LOGIN, CONF_SERVER: SERVER_INTERNATIONAL},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {
        CONF_USERNAME: "required",
        CONF_PASSWORD: "required",
    }


@pytest.mark.asyncio
async def test_client_generation_refusal_is_not_reported_as_bad_credentials(
    hass,
) -> None:
    """Code 1006062 is a client/server mix-up, not a wrong password (2026-12-07)."""
    with patch(
        "custom_components.felicity_energy.config_flow.async_login",
        new=AsyncMock(
            side_effect=FelicityClientUpgradeRequired(
                "Due to an upgrade of the Fsolar server, please update your app"
            )
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await _submit_login(hass, result)

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {"base": "server_upgrade_required"}


@pytest.mark.asyncio
async def test_options_flow_persists_the_settings(hass) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Felicity Test",
        data={CONF_AUTH_MODE: AUTH_MODE_DEMO},
        version=5,
        subentries_data=[
            {
                "subentry_type": SUBENTRY_PLANT,
                "data": {"plant_id": "demo", "device_sn": "DEMO"},
                "title": "Demo",
                "unique_id": "demo",
            }
        ],
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_SCAN_INTERVAL: 120,
            CONF_CREATE_DASHBOARD: True,
            CONF_ENABLE_CONTROLS: True,
        },
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_SCAN_INTERVAL] == 120
    assert "aggregated_dashboard" not in entry.options
    assert entry.options[CONF_ENABLE_CONTROLS] is True


@pytest.mark.asyncio
async def test_options_flow_keeps_controls_on_by_default(hass) -> None:
    """The customer asked for controls to be on by default."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Felicity Test",
        data={CONF_AUTH_MODE: AUTH_MODE_DEMO},
        version=5,
        subentries_data=[
            {
                "subentry_type": SUBENTRY_PLANT,
                "data": {"plant_id": "demo", "device_sn": "DEMO"},
                "title": "Demo",
                "unique_id": "demo",
            }
        ],
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)

    assert result["type"] is FlowResultType.FORM
    schema = result["data_schema"].schema
    controls = next(key for key in schema if key.schema == CONF_ENABLE_CONTROLS)
    assert controls.default() is True


@pytest.mark.asyncio
async def test_subentry_flow_offers_only_new_plants(hass) -> None:
    """Adding a plant from an existing account must not offer configured ones."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Felicity Account",
        data={
            CONF_AUTH_MODE: AUTH_MODE_LOGIN,
            CONF_USERNAME: LOGIN_INPUT[CONF_USERNAME],
            CONF_ACCESS_TOKEN: "token",
        },
        version=5,
        unique_id=account_fingerprint(
            AUTH_MODE_LOGIN, {**LOGIN_INPUT, CONF_AUTH_MODE: AUTH_MODE_LOGIN}
        ),
        subentries_data=[
            {
                "subentry_type": SUBENTRY_PLANT,
                "data": {"plant_id": "P1", "device_sn": "SN-1"},
                "title": "Home",
                "unique_id": "P1",
            }
        ],
    )
    entry.add_to_hass(hass)

    with patch(
        "custom_components.felicity_energy.config_flow._async_plant_candidates",
        new=AsyncMock(return_value=_plants()),
    ):
        result = await hass.config_entries.subentries.async_init(
            (entry.entry_id, SUBENTRY_PLANT),
            context={"source": config_entries.SOURCE_USER},
        )

    # Only P2 is left, so there is nothing to choose: it is added directly.
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["plant_id"] == "P2"
    assert set(entry.subentries)  # P1 stays, P2 is added by HA


@pytest.mark.asyncio
async def test_a_plant_without_data_blocks_the_entry(hass) -> None:
    """A plant that cannot be read must not create an unusable subentry."""
    with (
        patch(
            "custom_components.felicity_energy.config_flow.async_login",
            new=AsyncMock(return_value=LOGIN_RESULT),
        ),
        patch(
            "custom_components.felicity_energy.config_flow._async_plant_candidates",
            new=AsyncMock(return_value=_plants()),
        ),
        patch(
            "custom_components.felicity_energy.config_flow._async_validate_plants",
            new=AsyncMock(return_value="no_data"),
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await _submit_login(hass, result)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"plants": ["P1"]}
        )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "plants"
    assert result["errors"] == {"base": "no_data"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (FelicityAuthError("rejected"), "invalid_auth"),
        (FelicityConnectionError("offline"), "cannot_connect"),
        (FelicityNoDataError("empty"), "no_data"),
        (FelicityApiError("boom"), "api_error"),
    ],
)
async def test_plant_validation_keeps_the_error_classes_apart(
    hass, error: Exception, expected: str
) -> None:
    """Auth failures must not masquerade as "login succeeded, no data"."""
    client = AsyncMock()
    client.async_get_plant_snapshot.side_effect = error

    with patch(
        "custom_components.felicity_energy.config_flow._create_client",
        return_value=client,
    ):
        result = await _async_validate_plants(hass, {}, _plants()[:1])

    assert result == expected


@pytest.mark.asyncio
async def test_empty_plant_list_does_not_poll_a_snapshot(hass) -> None:
    """No plants is a clear abort, not a misleading "no data" login error."""
    client = AsyncMock()
    client.async_list_plants_for_selection.return_value = []

    with patch(
        "custom_components.felicity_energy.config_flow._create_client",
        return_value=client,
    ):
        result = await _async_plant_candidates(hass, {})

    assert result == []
    client.async_get_snapshot.assert_not_awaited()
