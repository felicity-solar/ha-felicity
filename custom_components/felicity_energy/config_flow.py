"""Config flow for Felicity Energy: one entry per account, one subentry per plant."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryData,
    ConfigSubentryFlow,
    OptionsFlow,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api_cloud import (
    DemoFelicityApiClient,
    FelicityApiClient,
    FelicityApiError,
    FelicityAuthError,
    FelicityClientConfig,
    FelicityClientUpgradeRequired,
    FelicityConnectionError,
    FelicityNoDataError,
    LoginResult,
    PlantCandidate,
    async_login,
    create_api_client,
)
from .const import (
    AUTH_MODE_DEMO,
    AUTH_MODE_LOGIN,
    AUTH_MODES,
    CONF_ACCESS_TOKEN,
    CONF_API_BASE_URL,
    CONF_AUTH_MODE,
    CONF_CREATE_DASHBOARD,
    CONF_ENABLE_CONTROLS,
    CONF_GRID_POWER_SIGN,
    CONF_OPEN_API_BASE_URL,
    CONF_OPEN_API_DATA_BASE_URL,
    CONF_PASSWORD,
    CONF_REF_TOKEN_EXPIRES_AT,
    CONF_REFRESH_TOKEN,
    CONF_SCAN_INTERVAL,
    CONF_SERVER,
    CONF_TOKEN_EXPIRES_AT,
    CONF_USERNAME,
    CONFIG_FLOW_VERSION,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_SERVER,
    DOMAIN,
    GRID_POWER_SIGNS,
    GRID_SIGN_POSITIVE_IMPORT,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
    SERVERS,
    SUBENTRY_PLANT,
    account_fingerprint,
    node_code,
    resolve_server,
)

_LOGGER = logging.getLogger(__name__)

CONF_PLANTS = "plants"

AUTH_MODE_SELECTOR = SelectSelector(
    SelectSelectorConfig(
        options=list(AUTH_MODES),
        mode="dropdown",
        translation_key="auth_mode",
    )
)

GRID_SIGN_SELECTOR = SelectSelector(
    SelectSelectorConfig(
        options=list(GRID_POWER_SIGNS),
        mode="dropdown",
        translation_key="grid_power_sign",
    )
)

# Two nodes: Home Assistant renders ``mode="list"`` with two options as a radio
# group, which is what the customer asked for (2026-12-10) — the same shape their
# own portal uses ("Global Site" / "Europe Site").
SERVER_SELECTOR = SelectSelector(
    SelectSelectorConfig(
        options=list(SERVERS),
        mode="list",
        translation_key="server",
    )
)


def _create_client(hass: HomeAssistant, data: Mapping[str, Any]) -> FelicityApiClient:
    """Create a real client; demo credentials are never accepted here."""
    config = FelicityClientConfig.from_mapping(data)
    session = async_get_clientsession(hass)
    client = create_api_client(session, config)
    if isinstance(client, DemoFelicityApiClient):
        raise FelicityAuthError("This configuration has no usable credentials")
    return client


async def _async_plant_candidates(
    hass: HomeAssistant, data: Mapping[str, Any]
) -> list[PlantCandidate]:
    """List the plants of an account without connecting any of them."""
    client = _create_client(hass, data)
    # An empty list is a real answer: the flow aborts with "no_plants" instead
    # of polling a snapshot that cannot exist. Polling here used to surface a
    # confusing "no live measurements" error on the login form even though the
    # credentials were fine.
    return await client.async_list_plants_for_selection()


async def _async_validate_plants(
    hass: HomeAssistant, data: Mapping[str, Any], plants: list[PlantCandidate]
) -> str | None:
    """Poll every selected plant once; return an error key or None.

    The entry is only created for plants that actually deliver a snapshot — a
    plant that cannot be read would leave a subentry with permanently
    unavailable entities.
    """
    client = _create_client(hass, data)
    for plant in plants:
        try:
            await client.async_get_plant_snapshot(plant.plant_id, plant.device_sn)
        except Exception as err:
            # Auth, connection and no-data failures used to collapse into
            # "no_data", which claimed the login succeeded. Keep them apart.
            _LOGGER.warning(
                "Could not read plant %s during setup: %s",
                plant.plant_id,
                type(err).__name__,
            )
            return _error_key(err)
    return None


_ERROR_KEYS: tuple[tuple[type[Exception], str], ...] = (
    (FelicityAuthError, "invalid_auth"),
    (FelicityConnectionError, "cannot_connect"),
    (FelicityNoDataError, "no_data"),
    # Before FelicityApiError: the cloud refused the client generation, which
    # the user can act on (node choice / integration update).
    (FelicityClientUpgradeRequired, "server_upgrade_required"),
    (FelicityApiError, "api_error"),
)


def _error_key(err: Exception) -> str:
    """Map a cloud exception to a translation key.

    One table for login and validation, so the two cannot drift apart.
    """
    for exc_type, key in _ERROR_KEYS:
        if isinstance(err, exc_type):
            # Known failures stay silent in the UI, but the log needs to know
            # which class it was. The message is not logged: API errors may
            # carry a server response body (AGENTS §3.2), and the login path
            # logs its own redacted reason.
            _LOGGER.debug("Felicity setup failed as %s (%s)", key, type(err).__name__)
            return key
    _LOGGER.exception("Unexpected error during Felicity setup", exc_info=err)
    return "unknown"


class FelicityConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the UI setup of Felicity Energy."""

    VERSION = CONFIG_FLOW_VERSION
    MINOR_VERSION = 1

    def __init__(self) -> None:
        self._auth_mode: str = AUTH_MODE_LOGIN
        self._server: str = DEFAULT_SERVER
        self._base_data: dict[str, Any] = {}
        self._reauth_entry: ConfigEntry | None = None
        self._login_data: dict[str, Any] = {}
        self._plants: dict[str, PlantCandidate] = {}
        self._selected_plants: list[str] = []
        self._plant_form_errors: dict[str, str] = {}

    # -- user ---------------------------------------------------------------

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """One dialog: node, authentication mode and credentials.

        The customer asked for the node, the login method and the credentials in
        the same form (2026-12-08) instead of two dialogs. Home Assistant cannot
        hide fields dynamically, so the credential fields stay visible for the
        demo mode and are simply optional there.
        """
        errors: dict[str, str] = {}

        if user_input is not None:
            self._auth_mode = str(user_input.get(CONF_AUTH_MODE) or AUTH_MODE_LOGIN)
            if self._auth_mode == AUTH_MODE_DEMO:
                return self._async_create_demo_entry()

            server = str(user_input.get(CONF_SERVER) or DEFAULT_SERVER)
            self._server = server if server in SERVERS else DEFAULT_SERVER
            username = str(user_input.get(CONF_USERNAME) or "").strip()
            password = str(user_input.get(CONF_PASSWORD) or "")
            if not username:
                errors[CONF_USERNAME] = "required"
            if not password:
                errors[CONF_PASSWORD] = "required"
            if not errors:
                try:
                    return await self._async_login(username, password)
                except Exception as err:
                    errors["base"] = _error_key(err)

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_SERVER, default=self._server): SERVER_SELECTOR,
                    vol.Required(CONF_AUTH_MODE, default=self._auth_mode): (
                        AUTH_MODE_SELECTOR
                    ),
                    vol.Optional(CONF_USERNAME, default=""): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.EMAIL)
                    ),
                    vol.Optional(CONF_PASSWORD, default=""): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                }
            ),
            errors=errors,
        )

    def _async_create_demo_entry(self) -> ConfigFlowResult:
        """Create the simulated entry used by the preview environments."""
        return self.async_create_entry(
            title="Felicity Energy (Demo)",
            data={CONF_AUTH_MODE: AUTH_MODE_DEMO},
            subentries=[
                ConfigSubentryData(
                    subentry_type=SUBENTRY_PLANT,
                    data={
                        "plant_id": "demo",
                        "plant_name": "Felicity Demo",
                        "device_sn": "DEMO-FELICITY-0001",
                    },
                    title="Felicity Demo",
                    unique_id="demo",
                )
            ],
        )

    # -- login mode (email + password → Open API token pair) -----------------

    async def _async_login(self, username: str, password: str) -> ConfigFlowResult:
        """Run the cloud login and continue with reauth or plant discovery.

        Raises the client exceptions; both callers translate them into form
        errors, so an unreachable cloud never bubbles up as an HTTP 500.
        """
        # Reauthentication and reconfigure keep the node of the entry: the
        # account lives on exactly one node and its plants were read from there.
        server = (
            self._stored_server() if self._reauth_entry is not None else self._server
        )
        api_base_url, open_api_base_url, open_api_data_base_url = resolve_server(server)

        if self._reauth_entry is not None:
            # Reconfigure is a re-login, not an account switch: the subentries
            # and their entities are keyed to the account.
            old_user = (
                str(self._reauth_entry.data.get(CONF_USERNAME) or "").strip().lower()
            )
            if old_user and username.strip().lower() != old_user:
                return self.async_abort(reason="account_change_not_supported")

        result: LoginResult = await async_login(
            async_get_clientsession(self.hass),
            username=username,
            # The Open API password Felicity issues for the account; the FSolar
            # app password answers 1002006 (verified live 2026-12-09).
            password=password,
            open_api_base_url=open_api_base_url,
            node=node_code(server),
        )
        self._login_data = {
            **self._base_data,
            CONF_SERVER: server,
            CONF_API_BASE_URL: api_base_url,
            CONF_OPEN_API_BASE_URL: open_api_base_url,
            CONF_OPEN_API_DATA_BASE_URL: open_api_data_base_url,
            CONF_AUTH_MODE: AUTH_MODE_LOGIN,
            CONF_USERNAME: username,
            CONF_ACCESS_TOKEN: result.access_token,
            CONF_REFRESH_TOKEN: result.refresh_token,
            CONF_TOKEN_EXPIRES_AT: result.token_expires_at,
            CONF_REF_TOKEN_EXPIRES_AT: result.ref_token_expires_at,
        }
        if self._reauth_entry is not None:
            # Reauth/reconfigure keeps the plants: only the tokens change.
            return self._async_finish_reauth()

        # The account may already be set up. Saying so right after the login is
        # friendlier than asking for plants first and aborting at the end — and
        # the abort text can name the right next step (add a plant to the
        # existing entry).
        fingerprint = account_fingerprint(AUTH_MODE_LOGIN, self._login_data)
        for other in self.hass.config_entries.async_entries(DOMAIN):
            if other.unique_id == fingerprint:
                return self.async_abort(reason="already_configured")

        plants = await _async_plant_candidates(self.hass, self._login_data)
        if not plants:
            # A clear message instead of "unknown error". The account exists,
            # but has no plant with a master or a stand-alone inverter.
            return self.async_abort(reason="no_plants")
        self._plants = {plant.plant_id: plant for plant in plants}
        if len(plants) == 1:
            # Exactly one choice: validate it and create the entry without a
            # selection dialog. A failed read falls back to the plant form so
            # the error stays visible and the user can retry.
            self._selected_plants = [plants[0].plant_id]
            error = await _async_validate_plants(
                self.hass, self._login_data, [plants[0]]
            )
            if error is None:
                return await self._async_create_account_entry()
            self._plant_form_errors = {"base": error}
        return await self.async_step_plants()

    async def async_step_login(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Collect the credentials for reauthentication and reconfigure.

        The node comes from the entry, so this form keeps the two fields every
        Home Assistant login form has.
        """
        errors: dict[str, str] = {}

        if user_input is not None:
            try:
                return await self._async_login(
                    str(user_input[CONF_USERNAME]), str(user_input[CONF_PASSWORD])
                )
            except Exception as err:
                errors["base"] = _error_key(err)

        return self.async_show_form(
            step_id="login",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_USERNAME): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.EMAIL)
                    ),
                    vol.Required(CONF_PASSWORD): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                }
            ),
            errors=errors,
        )

    def _stored_server(self) -> str:
        """Node of the entry being reauthenticated (International when absent)."""
        server = str(self._base_data.get(CONF_SERVER) or DEFAULT_SERVER)
        return server if server in SERVERS else DEFAULT_SERVER

    async def async_step_plants(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask which plants this entry should read."""
        errors: dict[str, str] = dict(self._plant_form_errors)
        self._plant_form_errors = {}

        if user_input is not None:
            selected = [str(item) for item in user_input.get(CONF_PLANTS, [])]
            if not selected:
                errors["base"] = "no_plants_selected"
            else:
                chosen = [self._plants[plant_id] for plant_id in selected]
                error = await _async_validate_plants(
                    self.hass, self._login_data, chosen
                )
                if error is None:
                    self._selected_plants = selected
                    return await self._async_create_account_entry()
                errors["base"] = error

        options = [
            {"value": plant.plant_id, "label": plant.label}
            for plant in sorted(
                self._plants.values(),
                key=lambda item: (item.plant_name or "", item.plant_id),
            )
        ]
        return self.async_show_form(
            step_id="plants",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_PLANTS): SelectSelector(
                        SelectSelectorConfig(
                            options=options,
                            multiple=True,
                            mode="list",
                            translation_key="plants",
                        )
                    )
                }
            ),
            errors=errors,
        )

    # -- completion ---------------------------------------------------------

    async def _async_create_account_entry(self) -> ConfigFlowResult:
        """Create the account entry with one subentry per selected plant."""
        cleaned = {
            key: value
            for key, value in self._login_data.items()
            if value not in (None, "")
        }
        cleaned[CONF_AUTH_MODE] = self._auth_mode

        subentries = []
        for plant_id in self._selected_plants:
            plant = self._plants[plant_id]
            subentries.append(
                ConfigSubentryData(
                    subentry_type=SUBENTRY_PLANT,
                    data={
                        "plant_id": plant.plant_id,
                        "plant_name": plant.plant_name,
                        "device_sn": plant.device_sn,
                        "device_model": plant.device_model,
                    },
                    title=plant.plant_name or plant.plant_id,
                    unique_id=plant.plant_id,
                )
            )

        title = (
            subentries[0]["title"]
            if len(subentries) == 1
            else f"Felicity {cleaned.get(CONF_USERNAME) or 'Energy'}"
        )
        # One entry per account: the identity is the account, not a device.
        await self.async_set_unique_id(account_fingerprint(self._auth_mode, cleaned))
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title=title,
            data=cleaned,
            subentries=subentries,
        )

    def _async_finish_reauth(self) -> ConfigFlowResult:
        """Update the tokens of an existing entry, keeping its plants."""
        entry = self._reauth_entry
        assert entry is not None
        merged = {**entry.data, **self._login_data}
        # The cloud may omit the expiry; keeping the old value would leave an
        # already-expired timestamp that triggers a refresh on every poll.
        for key in (
            CONF_TOKEN_EXPIRES_AT,
            CONF_REF_TOKEN_EXPIRES_AT,
            CONF_REFRESH_TOKEN,
        ):
            if key not in self._login_data:
                merged.pop(key, None)
        unique_id = account_fingerprint(AUTH_MODE_LOGIN, merged)
        if entry.unique_id != unique_id:
            for other in self.hass.config_entries.async_entries(DOMAIN):
                if other.entry_id != entry.entry_id and other.unique_id == unique_id:
                    return self.async_abort(reason="already_configured")
        return self.async_update_reload_and_abort(
            entry,
            data=merged,
            unique_id=unique_id if entry.unique_id != unique_id else None,
        )

    # -- reauthentication ---------------------------------------------------

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Re-enter credentials for an existing entry (three-dot menu)."""
        entry = self._get_reconfigure_entry()
        previous_mode = str(entry.data.get(CONF_AUTH_MODE, AUTH_MODE_LOGIN))
        if previous_mode == AUTH_MODE_DEMO:
            return self.async_abort(reason="reconfigure_not_supported")
        self._reauth_entry = entry
        self._base_data = dict(entry.data)
        self._auth_mode = AUTH_MODE_LOGIN
        return await self.async_step_login(user_input)

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start reauthentication for an expired token."""
        entry = self.hass.config_entries.async_get_entry(self.context["entry_id"])
        if entry is None:
            return self.async_abort(reason="reauth_not_supported")
        self._reauth_entry = entry
        self._base_data = dict(entry.data)
        previous_mode = str(entry.data.get(CONF_AUTH_MODE, AUTH_MODE_LOGIN))
        if previous_mode == AUTH_MODE_DEMO:
            return self.async_abort(reason="reauth_not_supported")
        self._auth_mode = AUTH_MODE_LOGIN
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask the user to start the credential renewal."""
        if user_input is not None:
            return await self.async_step_login()

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({}),
            description_placeholders={
                "mode": self._auth_mode,
            },
        )

    # -- subentries ---------------------------------------------------------

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """One subentry type: a plant."""
        return {SUBENTRY_PLANT: FelicityPlantSubentryFlow}

    # -- options ------------------------------------------------------------

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow."""
        return FelicityOptionsFlow()


def _plant_subentry_data(plant: PlantCandidate) -> dict[str, Any]:
    """Subentry payload for one plant (used by both paths of the add flow)."""
    return {
        "plant_id": plant.plant_id,
        "plant_name": plant.plant_name,
        "device_sn": plant.device_sn,
        "device_model": plant.device_model,
    }


class FelicityPlantSubentryFlow(ConfigSubentryFlow):
    """Add another plant to an existing account entry."""

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask which plant to add; already configured plants are not offered."""
        errors: dict[str, str] = {}
        entry = self._get_entry()
        if str(entry.data.get(CONF_AUTH_MODE) or "") == AUTH_MODE_DEMO:
            # A demo entry carries its single simulated plant. Listing plants
            # would need credentials the demo entry does not have, and the
            # unhandled error used to surface as an HTTP 500 in the UI.
            return self.async_abort(reason="demo_not_supported")

        configured = {
            str(subentry.data.get("plant_id"))
            for subentry in entry.subentries.values()
            if subentry.subentry_type == SUBENTRY_PLANT
        }
        try:
            candidates = await _async_plant_candidates(self.hass, entry.data)
        except Exception as err:
            # A rejected token or a dead connection must end in a form error,
            # never in a 500 that hides the reason from the user.
            errors["base"] = _error_key(err)
            candidates = []
        plants = {
            plant.plant_id: plant
            for plant in candidates
            if plant.plant_id not in configured
        }

        if user_input is not None:
            plant = plants.get(str(user_input.get(CONF_PLANTS)))
            if plant is None:
                errors["base"] = "no_plants_selected"
            else:
                return self.async_create_entry(
                    title=plant.plant_name or plant.plant_id,
                    data=_plant_subentry_data(plant),
                    unique_id=plant.plant_id,
                )

        if not plants and not errors:
            return self.async_abort(reason="no_plants_left")

        if len(plants) == 1 and user_input is None:
            # Exactly one plant is left: add it instead of asking a question
            # with a single answer.
            plant = next(iter(plants.values()))
            return self.async_create_entry(
                title=plant.plant_name or plant.plant_id,
                data=_plant_subentry_data(plant),
                unique_id=plant.plant_id,
            )

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_PLANTS): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                {"value": plant.plant_id, "label": plant.label}
                                for plant in sorted(
                                    plants.values(),
                                    key=lambda item: (
                                        item.plant_name or "",
                                        item.plant_id,
                                    ),
                                )
                            ],
                            mode="list",
                        )
                    )
                }
            ),
            errors=errors,
        )


class FelicityOptionsFlow(OptionsFlow):
    """Options for polling and the aggregated dashboard."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage integration options."""
        entry = self.config_entry
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_SCAN_INTERVAL,
                        default=entry.options.get(
                            CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL
                        ),
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=MIN_SCAN_INTERVAL,
                            max=MAX_SCAN_INTERVAL,
                            step=1,
                            mode=NumberSelectorMode.BOX,
                            unit_of_measurement="s",
                        )
                    ),
                    vol.Optional(
                        CONF_GRID_POWER_SIGN,
                        default=entry.options.get(
                            CONF_GRID_POWER_SIGN,
                            entry.data.get(
                                CONF_GRID_POWER_SIGN, GRID_SIGN_POSITIVE_IMPORT
                            ),
                        ),
                    ): GRID_SIGN_SELECTOR,
                    vol.Optional(
                        CONF_CREATE_DASHBOARD,
                        default=entry.options.get(CONF_CREATE_DASHBOARD, True),
                    ): BooleanSelector(),
                    vol.Optional(
                        CONF_ENABLE_CONTROLS,
                        default=entry.options.get(CONF_ENABLE_CONTROLS, True),
                    ): BooleanSelector(),
                }
            ),
        )


__all__ = ["FelicityConfigFlow", "FelicityOptionsFlow"]
