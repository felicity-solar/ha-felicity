"""Config flow for Felicity Energy: one entry per account, one subentry per plant."""

from __future__ import annotations

import json
import logging
import math
from collections.abc import Mapping
from typing import Any, Final

import voluptuous as vol
from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentry,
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
    FelicityError,
    FelicityNoDataError,
    FelicityOpenApiDisabledError,
    LoginResult,
    PlantCandidate,
    async_login,
    create_api_client,
)
from .const import (
    AUTH_MODE_DEMO,
    AUTH_MODE_LOGIN,
    AUTH_MODE_MODBUS,
    CONF_ACCESS_TOKEN,
    CONF_API_BASE_URL,
    CONF_AUTH_MODE,
    CONF_CONNECTION,
    CONF_CREATE_DASHBOARD,
    CONF_DEVICE_SN,
    CONF_ENABLE_CONTROLS,
    CONF_GRID_POWER_SIGN,
    CONF_MODBUS_DEVICE_NAME,
    CONF_MODBUS_DEVICE_SUB_TYPE,
    CONF_MODBUS_DEVICE_TYPE,
    CONF_MODBUS_HOST,
    CONF_MODBUS_PORT,
    CONF_MODBUS_PROFILE,
    CONF_MODBUS_UNIT_ID,
    CONF_OPEN_API_BASE_URL,
    CONF_OPEN_API_DATA_BASE_URL,
    CONF_PASSWORD,
    CONF_PLANT_ID,
    CONF_REF_TOKEN_EXPIRES_AT,
    CONF_REFRESH_TOKEN,
    CONF_SCAN_INTERVAL,
    CONF_SERVER,
    CONF_TOKEN_EXPIRES_AT,
    CONF_USERNAME,
    CONFIG_FLOW_VERSION,
    CONNECTION_CLOUD,
    CONNECTION_LOCAL_TCP,
    CONNECTION_MODES,
    DEFAULT_MODBUS_PORT,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_SERVER,
    DOMAIN,
    GRID_POWER_SIGNS,
    GRID_SIGN_POSITIVE_IMPORT,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
    SERVERS,
    SUBENTRY_MODBUS_DEVICE,
    SUBENTRY_PLANT,
    account_fingerprint,
    node_code,
    resolve_server,
)
from .modbus_device import FelicityModbusDevice
from .modbus_profiles import (
    ProfileTrialRead,
    UnsupportedModbusProfileError,
    get_profile,
    match_profile_id_by_device_class,
)
from .modbus_subentry import endpoint_label as _tcp_endpoint
from .modbus_subentry import endpoint_taken
from .modbus_subentry import plant_groups as _tcp_plant_groups
from .modbus_subentry import plant_id as _tcp_plant_id
from .modbus_tcp_link import TcpUnitPool

_LOGGER = logging.getLogger(__name__)

_ROLE_NAMES: Final[Mapping[int, str]] = {
    0: "standalone",
    1: "slave",
    2: "master",
}


def _role_value(role: Any) -> str:
    """Serialise a ``DeviceRole`` for the setup dialog without guessing."""
    if role is None:
        return "unknown"
    try:
        return _ROLE_NAMES.get(int(role), "unknown")
    except (TypeError, ValueError):
        return "unknown"


CONF_PLANTS = "plants"
CONF_LOGIN_METHOD = "login_method"
CONF_TCP_ADD_ANOTHER = "add_another"
CONF_TCP_EDIT = "edit"
PLANT_NAME = "plant_name"
CONF_MODBUS_DEVICE_MODEL = "device_model"

# The only credential Felicity issues for the cloud data API. Kept as a
# selector so the dialog names the method explicitly, like the mock-up.
LOGIN_METHODS: Final = ("open_api",)

CONNECTION_SELECTOR = SelectSelector(
    SelectSelectorConfig(
        options=list(CONNECTION_MODES),
        mode="list",
        translation_key="connection",
    )
)

LOGIN_METHOD_SELECTOR = SelectSelector(
    SelectSelectorConfig(
        options=list(LOGIN_METHODS),
        mode="dropdown",
        translation_key="login_method",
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
        except FelicityOpenApiDisabledError as err:
            # The mandatory live endpoint is rejected: this plant can never
            # deliver data, so setup must stop with the API error.
            _LOGGER.warning(
                "Could not read plant %s during setup: %s",
                plant.plant_id,
                type(err).__name__,
            )
            return _error_key(err)
        except FelicityNoDataError:
            # The Open API answered, but the inverter currently reports no
            # live values (offline, asleep, or between uploads). That is a
            # temporary state, not a broken configuration: create the entry so
            # the coordinator can pick the values up when the device reports
            # again. Its entities stay unavailable/unknown until then; no
            # values are invented here.
            _LOGGER.info(
                "Plant %s has no live readings right now; setup continues and "
                "its entities stay unavailable until the device reports",
                plant.plant_id,
            )
        except Exception as err:
            # Auth, connection and API failures must stay apart from the
            # temporary "no reading yet" case above.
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


def _verified_profile_ids() -> tuple[str, ...]:
    """Public profile ids: verified profiles only, never simulated samples."""
    from .modbus_profiles import VERIFIED_PROFILES

    return tuple(sorted(VERIFIED_PROFILES))


def _modbus_error_key(err: Exception) -> str:
    """Map a Modbus trial-read exception to a stable translation key."""
    from modbus_connection.exceptions import ModbusExceptionError

    if isinstance(err, UnsupportedModbusProfileError):
        return "unsupported_profile"
    if isinstance(err, FelicityNoDataError):
        return "no_modbus_data"
    if isinstance(err, FelicityConnectionError):
        # The link layer maps a missing YAML hub to a connection error too,
        # but config flow needs the more actionable "configure a hub" message.
        message = str(err).lower()
        if "not configured" in message or "no get_hub" in message:
            return "modbus_hub_missing"
        return "cannot_connect"
    if isinstance(err, ModbusExceptionError):
        # The device answered and refused a register block: the endpoint is
        # reachable, the register map is not the one this profile expects.
        return "modbus_register_rejected"
    if isinstance(err, FelicityError):
        return "modbus_unit_mismatch"
    return "unknown"


def _as_whole_number(value: Any) -> int | None:
    """Parse a number field without inventing a value.

    Home Assistant's ``NumberSelector`` hands the flow a float (``502.0`` for
    the port field), so a plain ``int(str(value))`` would reject the form's own
    default. Only whole numbers pass; a fractional or non-numeric value stays
    ``None`` instead of being rounded.
    """
    if isinstance(value, bool):
        return None
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or not number.is_integer():
        return None
    return int(number)


def _as_port(value: Any) -> int | None:
    """Parse a TCP port, returning None for anything outside 1..65535."""
    port = _as_whole_number(value)
    return port if port is not None and 1 <= port <= 65535 else None


def _as_unit(value: Any) -> int | None:
    """Parse a Modbus unit id, returning None outside 1..247."""
    unit = _as_whole_number(value)
    return unit if unit is not None and 1 <= unit <= 247 else None


def _tcp_device_subentry(
    plant_id: str, device: Mapping[str, Any]
) -> ConfigSubentryData:
    """Build one device subentry from a trial-read device dict."""
    host = str(device.get(CONF_MODBUS_HOST) or "").strip()
    port = int(device.get(CONF_MODBUS_PORT) or DEFAULT_MODBUS_PORT)
    unit = int(device.get(CONF_MODBUS_UNIT_ID) or 1)
    label = _tcp_endpoint(device)
    name = str(device.get(CONF_MODBUS_DEVICE_NAME) or "").strip()
    model = device.get(CONF_MODBUS_DEVICE_MODEL)
    title = name or (f"{model} ({label})" if model else label)
    return ConfigSubentryData(
        subentry_type=SUBENTRY_MODBUS_DEVICE,
        data={
            CONF_PLANT_ID: plant_id,
            CONF_MODBUS_HOST: host,
            CONF_MODBUS_PORT: port,
            CONF_MODBUS_UNIT_ID: unit,
            CONF_MODBUS_PROFILE: device.get(CONF_MODBUS_PROFILE),
            CONF_MODBUS_DEVICE_TYPE: device.get(CONF_MODBUS_DEVICE_TYPE),
            CONF_MODBUS_DEVICE_SUB_TYPE: device.get(CONF_MODBUS_DEVICE_SUB_TYPE),
            CONF_MODBUS_DEVICE_NAME: title,
            CONF_DEVICE_SN: device.get(CONF_DEVICE_SN),
            CONF_MODBUS_DEVICE_MODEL: model,
        },
        title=title,
        unique_id=f"modbus|{host}|{port}|unit|{unit}",
    )


async def _async_tcp_trial_read(
    host: str, port: int, unit_id: int
) -> tuple[str | None, str, dict[str, Any]]:
    """Read one endpoint and return the verified profile that identifies it.

    Every verified profile is tried; the device-class registers select the
    register table and the model prefix remains a fallback.  Nothing is
    guessed: no match, no profile.  The role reported here is diagnostics only
    and never authorises a write.
    """
    profiles = _verified_profile_ids()
    if not profiles:
        return "no_verified_profiles", "", {}
    pool = TcpUnitPool()
    reads: list[ProfileTrialRead] = []
    identities: dict[str, dict[str, Any]] = {}
    answered = False
    first_error: Exception | None = None
    try:
        for profile_id in profiles:
            try:
                profile = get_profile(profile_id)
                unit = await pool.async_get_unit(host, port, unit_id)
                device = FelicityModbusDevice(unit, profile=profile)
                await device.async_update()
            except Exception as err:  # a profile that cannot read is skipped
                first_error = first_error or err
                continue
            answered = True
            snapshot = device.to_snapshot()
            if not snapshot.has_any_value:
                continue
            device_type, device_sub_type = device.device_class_codes()
            reads.append(
                ProfileTrialRead(
                    profile_id=profile_id,
                    model=snapshot.device_model,
                    device_type=device_type,
                    device_sub_type=device_sub_type,
                )
            )
            identities[profile_id] = {
                CONF_DEVICE_SN: snapshot.device_sn,
                CONF_MODBUS_DEVICE_MODEL: snapshot.device_model,
                CONF_MODBUS_DEVICE_TYPE: device_type,
                CONF_MODBUS_DEVICE_SUB_TYPE: device_sub_type,
                "_role": device.verified_role(),
            }
    finally:
        await pool.async_close()

    profile_id, reason = match_profile_id_by_device_class(reads)
    if profile_id is None:
        if reason == "unsupported_class":
            return "modbus_device_class_unsupported", "", {}
        if answered:
            return "modbus_profile_unmatched", "", {}
        if isinstance(first_error, FelicityConnectionError):
            # The cloud wording of ``cannot_connect`` would hide the endpoint.
            return "modbus_cannot_connect", "", {}
        if isinstance(first_error, FelicityError):
            return _modbus_error_key(first_error), "", {}
        if first_error is not None:
            # A device that answers with a Modbus exception is reachable; say
            # so instead of blaming the connection.
            key = _modbus_error_key(first_error)
            return ("cannot_connect" if key == "unknown" else key), "", {}
        return "no_modbus_data", "", {}
    identity = identities[profile_id]
    identity[CONF_DEVICE_SN] = identity.get(CONF_DEVICE_SN) or f"{host}:{port}"
    return None, profile_id, identity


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
        # Local TCP setup accumulates one dict per trial-read inverter.
        self._tcp_devices: list[dict[str, Any]] = []
        self._tcp_draft: dict[str, Any] = {}

    # -- user ---------------------------------------------------------------

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask where the data comes from.

        Customer mock-up 2026-12-14: the connection type decides the rest of the
        dialog. Home Assistant cannot hide fields dynamically, so the cloud
        credentials moved to their own step: a local TCP user never sees an
        e-mail or password field, and neither is required there.
        """
        # On a fresh install no config entry exists yet, so Home Assistant does
        # not call async_setup. Register the custom dialog assets when the first
        # setup step is opened so a browser reload picks up the custom UI.
        from . import _async_register_frontend

        await _async_register_frontend(self.hass)

        errors: dict[str, str] = {}
        connection = CONNECTION_CLOUD

        if user_input is not None:
            # Preview environments still create their demo entry through this
            # step by posting ``auth_mode`` only; the dialog never offers it.
            if str(user_input.get(CONF_AUTH_MODE) or "") == AUTH_MODE_DEMO:
                return self._async_create_demo_entry()

            connection = str(user_input.get(CONF_CONNECTION) or CONNECTION_CLOUD)
            if connection not in CONNECTION_MODES:
                connection = CONNECTION_CLOUD
            if connection == CONNECTION_LOCAL_TCP:
                # The missing prerequisite belongs here, before the five-field
                # device form: without a verified register profile the trial
                # read cannot succeed, so the device form could only fail
                # (``_async_tcp_trial_read`` returns ``no_verified_profiles``
                # without touching the network).
                if not _verified_profile_ids():
                    errors["base"] = "no_verified_profiles"
                else:
                    return await self.async_step_tcp_device()
            else:
                self._auth_mode = AUTH_MODE_LOGIN
                return await self.async_step_cloud_login()

        return self.async_show_form(
            step_id="user",
            # ``extra`` only lets the hidden ``auth_mode: demo`` through, which
            # the PR provisioner posts to this step (scripts/pr-infra/
            # provision_ha.py); the dialog itself renders the connection only.
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_CONNECTION, default=connection
                    ): CONNECTION_SELECTOR,
                },
                extra=vol.ALLOW_EXTRA,
            ),
            errors=errors,
        )

    async def async_step_cloud_login(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Collect the cloud node, login method and credentials."""
        errors: dict[str, str] = {}

        if user_input is not None:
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
            step_id="cloud_login",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_SERVER, default=self._server): SERVER_SELECTOR,
                    vol.Required(
                        CONF_LOGIN_METHOD, default=LOGIN_METHODS[0]
                    ): LOGIN_METHOD_SELECTOR,
                    vol.Required(CONF_USERNAME, default=""): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.EMAIL)
                    ),
                    vol.Required(CONF_PASSWORD, default=""): TextSelector(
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

    # -- local TCP (the integration owns the connection) ---------------------

    async def async_step_tcp_device(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Collect one inverter endpoint and the plant it belongs to.

        One device per dialog: Home Assistant forms cannot add rows. The
        description lists what has been added and which plants will merge,
        which is the part of the mock-up a form can carry.
        """
        errors: dict[str, str] = {}
        draft = self._tcp_draft

        if user_input is not None:
            if str(user_input.get(CONF_CONNECTION) or "") == CONNECTION_CLOUD:
                return await self.async_step_user()
            host = str(user_input.get(CONF_MODBUS_HOST) or "").strip()
            plant_name = str(user_input.get(PLANT_NAME) or "").strip()
            device_name = str(user_input.get(CONF_MODBUS_DEVICE_NAME) or "").strip()
            port = _as_port(user_input.get(CONF_MODBUS_PORT))
            unit_id = _as_unit(user_input.get(CONF_MODBUS_UNIT_ID))
            if (
                not host
                or "/" in host
                or "://" in host
                or any(char.isspace() for char in host)
            ):
                errors[CONF_MODBUS_HOST] = "invalid_host"
            if port is None:
                errors[CONF_MODBUS_PORT] = "invalid_port"
            if unit_id is None:
                errors[CONF_MODBUS_UNIT_ID] = "invalid_unit_id"
            if not plant_name:
                errors[PLANT_NAME] = "required"
            if (
                not errors
                and port is not None
                and unit_id is not None
                and endpoint_taken(self._tcp_pending_entry(), host, port, unit_id)
            ):
                errors["base"] = "endpoint_taken"
            if not errors and port is not None and unit_id is not None:
                error, profile_id, identity = await _async_tcp_trial_read(
                    host, port, unit_id
                )
                if error is not None:
                    errors["base"] = error
                else:
                    self._tcp_devices.append(
                        {
                            CONF_MODBUS_HOST: host,
                            CONF_MODBUS_PORT: port,
                            CONF_MODBUS_UNIT_ID: unit_id,
                            CONF_MODBUS_PROFILE: profile_id,
                            PLANT_NAME: plant_name,
                            CONF_MODBUS_DEVICE_NAME: device_name,
                            CONF_DEVICE_SN: identity.get(CONF_DEVICE_SN),
                            CONF_MODBUS_DEVICE_MODEL: identity.get(
                                CONF_MODBUS_DEVICE_MODEL
                            ),
                        }
                    )
                    self._tcp_draft = {}
                    return await self.async_step_tcp_add_another()
            self._tcp_draft = draft = {
                CONF_MODBUS_HOST: host,
                CONF_MODBUS_PORT: port if port is not None else "",
                CONF_MODBUS_UNIT_ID: unit_id if unit_id is not None else 1,
                PLANT_NAME: plant_name,
                CONF_MODBUS_DEVICE_NAME: device_name,
            }

        return self.async_show_form(
            step_id="tcp_device",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_CONNECTION, default=CONNECTION_LOCAL_TCP
                    ): CONNECTION_SELECTOR,
                    vol.Required(
                        CONF_MODBUS_HOST, default=str(draft.get(CONF_MODBUS_HOST, ""))
                    ): TextSelector(),
                    vol.Required(
                        CONF_MODBUS_PORT,
                        default=draft.get(CONF_MODBUS_PORT) or DEFAULT_MODBUS_PORT,
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=1, max=65535, step=1, mode=NumberSelectorMode.BOX
                        )
                    ),
                    vol.Required(
                        PLANT_NAME, default=str(draft.get(PLANT_NAME, ""))
                    ): TextSelector(),
                    vol.Optional(
                        CONF_MODBUS_UNIT_ID, default=draft.get(CONF_MODBUS_UNIT_ID, 1)
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=1, max=247, step=1, mode=NumberSelectorMode.BOX
                        )
                    ),
                    vol.Optional(
                        CONF_MODBUS_DEVICE_NAME,
                        default=str(draft.get(CONF_MODBUS_DEVICE_NAME, "")),
                    ): TextSelector(),
                }
            ),
            errors=errors,
            description_placeholders={
                "devices": self._tcp_device_summary(),
                "plants": self._tcp_plant_summary(),
            },
        )

    async def async_step_tcp_add_another(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask whether another endpoint should be added."""
        if user_input is not None:
            if user_input.get(CONF_TCP_ADD_ANOTHER, True):
                return await self.async_step_tcp_device()
            return await self.async_step_tcp_confirm()

        return self.async_show_form(
            step_id="tcp_add_another",
            data_schema=vol.Schema(
                {vol.Optional(CONF_TCP_ADD_ANOTHER, default=True): BooleanSelector()}
            ),
            description_placeholders={
                "devices": self._tcp_device_summary(),
                "plants": self._tcp_plant_summary(),
            },
        )

    async def async_step_tcp_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the merged plants and create the entry."""
        if not self._tcp_devices:
            return self.async_abort(reason="modbus_no_devices")
        if user_input is not None:
            if user_input.get(CONF_TCP_EDIT):
                return await self.async_step_tcp_device()
            return await self._async_create_tcp_entry()

        groups = _tcp_plant_groups(self._tcp_devices)
        devices_payload = [
            {
                "name": name,
                "members": [
                    {
                        "endpoint": _tcp_endpoint(member),
                        "device_name": str(member.get(CONF_MODBUS_DEVICE_NAME) or ""),
                        "profile": str(member.get(CONF_MODBUS_PROFILE) or ""),
                    }
                    for member in members
                ],
            }
            for _key, name, members in groups
        ]
        return self.async_show_form(
            step_id="tcp_confirm",
            data_schema=vol.Schema(
                {vol.Optional(CONF_TCP_EDIT, default=False): BooleanSelector()}
            ),
            description_placeholders={
                "plants": self._tcp_plant_summary(),
                "devices": self._tcp_device_summary(),
                "devices_json": json.dumps(devices_payload, ensure_ascii=False),
            },
        )

    def _tcp_device_summary(self) -> str:
        """One line per endpoint for the form description."""
        return "\n".join(
            f"{_tcp_endpoint(device)} · {device.get(PLANT_NAME)}"
            for device in self._tcp_devices
        )

    def _tcp_plant_summary(self) -> str:
        """Merged plant view, mirroring the mock-up preview."""
        return "\n".join(
            f"{name}: " + ", ".join(_tcp_endpoint(member) for member in members)
            for _key, name, members in _tcp_plant_groups(self._tcp_devices)
        )

    def _tcp_pending_entry(self) -> Any:
        """A dict-like view of the pending entry for duplicate checks."""
        pending = type("_Pending", (), {})()
        pending.subentries = {
            f"pending_{index}": ConfigSubentryData(
                subentry_type=SUBENTRY_MODBUS_DEVICE,
                data=dict(device),
                title=_tcp_endpoint(device),
                unique_id=f"pending|{index}",
            )
            for index, device in enumerate(self._tcp_devices)
        }
        return pending

    async def _async_create_tcp_entry(self) -> ConfigFlowResult:
        """Create one entry with a plant subentry per merged name."""
        groups = _tcp_plant_groups(self._tcp_devices)
        taken: set[str] = set()
        subentries: list[ConfigSubentryData] = []
        for _key, name, members in groups:
            plant_id = _tcp_plant_id(name, taken)
            taken.add(plant_id)
            subentries.append(
                ConfigSubentryData(
                    subentry_type=SUBENTRY_PLANT,
                    data={CONF_PLANT_ID: plant_id, PLANT_NAME: name},
                    title=name,
                    unique_id=plant_id,
                )
            )
            subentries.extend(
                _tcp_device_subentry(plant_id, member) for member in members
            )

        endpoints = sorted({_tcp_endpoint(device) for device in self._tcp_devices})
        await self.async_set_unique_id("modbus|tcp|" + "|".join(endpoints))
        self._abort_if_unique_id_configured()
        title = groups[0][1] if len(groups) == 1 else "Felicity Energy (Local TCP)"
        return self.async_create_entry(
            title=title,
            data={CONF_AUTH_MODE: AUTH_MODE_MODBUS},
            subentries=subentries,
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
        plants_payload = [
            {
                "plant_id": plant.plant_id,
                "plant_name": plant.plant_name or plant.plant_id,
                "device_count": plant.device_count,
                "is_parallel": plant.is_parallel,
                "devices": [
                    {
                        "device_sn": item.device_sn,
                        "model": item.model,
                        "role": _role_value(item.role),
                        "device_type": item.device_type,
                    }
                    for item in plant.devices
                ],
            }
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
            description_placeholders={
                "plants_json": json.dumps(plants_payload, ensure_ascii=False)
            },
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
        if previous_mode in (AUTH_MODE_DEMO, AUTH_MODE_MODBUS):
            # A Modbus entry has no credentials; hub name is its identity and
            # cannot be edited in place. Devices/plants are managed as subentries.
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
        if previous_mode in (AUTH_MODE_DEMO, AUTH_MODE_MODBUS):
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
        """Plant subentries for all entries; devices for Modbus hubs only."""
        if str(config_entry.data.get(CONF_AUTH_MODE, "")) == AUTH_MODE_MODBUS:
            return {
                SUBENTRY_PLANT: FelicityModbusPlantSubentryFlow,
                SUBENTRY_MODBUS_DEVICE: FelicityModbusDeviceSubentryFlow,
            }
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


class FelicityModbusPlantSubentryFlow(ConfigSubentryFlow):
    """Add a plant to an existing local-TCP entry."""

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Collect a plant name; devices are grouped under it by name."""
        errors: dict[str, str] = {}
        entry = self._get_entry()
        configured_names = {
            str(sub.data.get(PLANT_NAME) or "").strip().casefold()
            for sub in entry.subentries.values()
            if sub.subentry_type == SUBENTRY_PLANT
        }
        taken_ids = {
            str(sub.data.get(CONF_PLANT_ID) or "")
            for sub in entry.subentries.values()
            if sub.subentry_type == SUBENTRY_PLANT
        }
        if user_input is not None:
            name = str(user_input.get(PLANT_NAME) or "").strip()
            if not name:
                errors[PLANT_NAME] = "required"
            elif name.casefold() in configured_names:
                errors[PLANT_NAME] = "already_configured"
            if not errors:
                plant_id = _tcp_plant_id(name, taken_ids)
                return self.async_create_entry(
                    title=name,
                    data={CONF_PLANT_ID: plant_id, PLANT_NAME: name},
                    unique_id=f"tcp|plant|{plant_id}",
                )

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({vol.Required(PLANT_NAME): TextSelector()}),
            errors=errors,
        )


class FelicityModbusDeviceSubentryFlow(ConfigSubentryFlow):
    """Add or reconfigure one inverter on the local TCP connection."""

    def _existing_subentry(self) -> ConfigSubentry | None:
        """The subentry being reconfigured, or None when adding a new one."""
        if self.source != SOURCE_RECONFIGURE:
            return None
        return self._get_reconfigure_subentry()

    def _plant_ids(self, entry: ConfigEntry) -> list[str]:
        return sorted(
            {
                str(sub.data.get(CONF_PLANT_ID) or "")
                for sub in entry.subentries.values()
                if sub.subentry_type == SUBENTRY_PLANT
            }
            - {""}
        )

    def _device_schema(self, entry: ConfigEntry) -> vol.Schema:
        plant_ids = self._plant_ids(entry)
        return vol.Schema(
            {
                vol.Required(CONF_MODBUS_HOST, default=""): TextSelector(),
                vol.Required(
                    CONF_MODBUS_PORT, default=DEFAULT_MODBUS_PORT
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=1, max=65535, step=1, mode=NumberSelectorMode.BOX
                    )
                ),
                vol.Required(
                    CONF_PLANT_ID, default=plant_ids[0] if plant_ids else ""
                ): SelectSelector(
                    SelectSelectorConfig(options=plant_ids, mode="dropdown")
                ),
                vol.Optional(CONF_MODBUS_UNIT_ID, default=1): NumberSelector(
                    NumberSelectorConfig(
                        min=1, max=247, step=1, mode=NumberSelectorMode.BOX
                    )
                ),
                vol.Optional(CONF_MODBUS_DEVICE_NAME, default=""): TextSelector(),
            }
        )

    async def _async_process(
        self, user_input: dict[str, Any], *, step_id: str, reconfigure: bool
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        entry = self._get_entry()
        plant_ids = self._plant_ids(entry)
        existing = self._existing_subentry() if reconfigure else None
        exclude = existing.subentry_id if existing is not None else ""

        host = str(user_input.get(CONF_MODBUS_HOST) or "").strip()
        name = str(user_input.get(CONF_MODBUS_DEVICE_NAME) or "").strip()
        plant_id = str(user_input.get(CONF_PLANT_ID) or "")
        port = _as_port(user_input.get(CONF_MODBUS_PORT))
        unit_id = _as_unit(user_input.get(CONF_MODBUS_UNIT_ID))
        if (
            not host
            or "/" in host
            or "://" in host
            or any(char.isspace() for char in host)
        ):
            errors[CONF_MODBUS_HOST] = "invalid_host"
        if port is None:
            errors[CONF_MODBUS_PORT] = "invalid_port"
        if unit_id is None:
            errors[CONF_MODBUS_UNIT_ID] = "invalid_unit_id"
        if not plant_id or plant_id not in plant_ids:
            errors[CONF_PLANT_ID] = "required"
        if (
            not errors
            and port is not None
            and unit_id is not None
            and endpoint_taken(entry, host, port, unit_id, exclude=exclude)
        ):
            errors["base"] = "endpoint_taken"
        if not errors and port is not None and unit_id is not None:
            error, profile_id, identity = await _async_tcp_trial_read(
                host, port, unit_id
            )
            if error is not None:
                errors["base"] = error
            else:
                subentry = _tcp_device_subentry(
                    plant_id,
                    {
                        CONF_MODBUS_HOST: host,
                        CONF_MODBUS_PORT: port,
                        CONF_MODBUS_UNIT_ID: unit_id,
                        CONF_MODBUS_PROFILE: profile_id,
                        CONF_MODBUS_DEVICE_NAME: name,
                        CONF_DEVICE_SN: identity.get(CONF_DEVICE_SN),
                        CONF_MODBUS_DEVICE_MODEL: identity.get(
                            CONF_MODBUS_DEVICE_MODEL
                        ),
                    },
                )
                if existing is not None:
                    # ``async_update_and_abort`` reloads through the update
                    # listener with the new endpoint and title.
                    return self.async_update_and_abort(
                        entry,
                        existing,
                        title=subentry["title"],
                        data_updates=subentry["data"],
                        unique_id=subentry["unique_id"],
                    )
                return self.async_create_entry(
                    title=subentry["title"],
                    data=subentry["data"],
                    unique_id=subentry["unique_id"],
                )

        return self.async_show_form(
            step_id=step_id, data_schema=self._device_schema(entry), errors=errors
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add a device to the existing local-TCP entry."""
        entry = self._get_entry()
        if not self._plant_ids(entry):
            return self.async_abort(reason="modbus_source_device_missing")
        if not _verified_profile_ids():
            # Abort instead of showing a five-field form that could only answer
            # ``no_verified_profiles`` after a trial read that never runs.
            return self.async_abort(reason="no_verified_profiles")
        if user_input is not None:
            return await self._async_process(
                user_input, step_id="user", reconfigure=False
            )
        return self.async_show_form(
            step_id="user", data_schema=self._device_schema(entry)
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Reconfigure an existing device, excluding its own endpoint."""
        entry = self._get_entry()
        if not self._plant_ids(entry):
            return self.async_abort(reason="modbus_source_device_missing")
        if user_input is not None:
            return await self._async_process(
                user_input, step_id="reconfigure", reconfigure=True
            )
        subentry = self._get_reconfigure_subentry()
        suggested = {
            CONF_MODBUS_HOST: subentry.data.get(CONF_MODBUS_HOST),
            CONF_MODBUS_PORT: subentry.data.get(CONF_MODBUS_PORT),
            CONF_PLANT_ID: subentry.data.get(CONF_PLANT_ID),
            CONF_MODBUS_UNIT_ID: subentry.data.get(CONF_MODBUS_UNIT_ID),
            CONF_MODBUS_DEVICE_NAME: subentry.data.get(CONF_MODBUS_DEVICE_NAME),
        }
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                self._device_schema(entry), suggested
            ),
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
