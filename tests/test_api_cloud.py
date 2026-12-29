"""Tests for the pure parsing helpers and the HTTP client."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from custom_components.felicity_energy.api_cloud import (
    DemoFelicityApiClient,
    FelicityApiClient,
    FelicityApiError,
    FelicityAuthError,
    FelicityClientConfig,
    FelicityConnectionError,
    FelicityNoDataError,
    FelicityOpenApiDisabledError,
    _to_epoch_seconds,
    _unwrap_envelope,
    create_api_client,
)
from custom_components.felicity_energy.const import (
    AUTH_MODE_DEMO,
    AUTH_MODE_LOGIN,
    EU_API_BASE_URL,
    EU_OPEN_API_BASE_URL,
    GRID_SIGN_POSITIVE_EXPORT,
    SERVER_EUROPE,
    SERVER_INTERNATIONAL,
    account_fingerprint,
)
from custom_components.felicity_energy.open_api import (
    history_records,
    parse_device_history,
)

REAL_FLOW = {
    "pvTotalPower": 110.0,
    "battSoc": 22.0,
    "batteryCharging": 0.0,
    "batteryDischarge": 31.0,
    "meterPower": 0.0,
    "acTtlInPower": 0.0,
    "workModeStr": "Zero Export To CT",
    "dataTimeStr": "2026-10-25 12:00:00",
}

# Spec-confirmed fields for the hybrid path (mapping specification 2026-11-10):
# numbers arrive as strings and deliberately differ from REAL_FLOW so the
# merge precedence is observable.
REAL_DEVICE_POWER = {
    "deviceSn": "SN1",
    "pvPower": "115",
    "emsSoc": "55",
    "emsPower": "-30",
    "gridPower": "999",
    "meterPower": "500",
}
REAL_DEVICE_BASIC = {
    "deviceSn": "SN1",
    "deviceModel": "IVGM-5K",
    "collectorSn": "COL-1",
    "status": "normal",
}
REAL_DEVICE_SETTING = {
    "deviceSn": "SN1",
    "operatedMode": 2,
    "gridAutoStartChargeSoc": 20,
    "gridAutoExitChargeSoc": 80,
    "genAutoStartChargeSoc": 30,
    "genAutoExitChargeSoc": 90,
    "batteryMaxChargedCurrent": 50,
    "batteryMaxDischargeCurrent": 45,
}


WARN_EVENTS = [
    {
        "deviceSn": "SN1",
        "warringName": "Meter comm fail",
        "warringType": "F",
        "warnCode": "42",
        "dataTimeStr": "2026-11-12 09:41",
        "timeZone": "UTC+1",
    }
]


HISTORY_EVENTS = {
    "dataList": [
        {
            "deviceSn": "SN1",
            "deviceDataTime": "2026-11-12 09:40:00",
            "devTempMax": "54.2",
            "devTempMin": "42.0",
            "tempMax": "28.3",
            "tempMin": "26.6",
        }
    ]
}


def _open_responses(
    warns: list[dict[str, Any]] | None = None,
    history: Any = None,
) -> list[FakeResponse]:
    """The five Open API responses one poll consumes, in call order."""
    return [
        _envelope(REAL_DEVICE_POWER),
        _envelope(REAL_DEVICE_BASIC),
        _envelope(REAL_DEVICE_SETTING),
        _envelope(HISTORY_EVENTS if history is None else history),
        _envelope(warns or []),
    ]


class FakeResponse:
    """Minimal aiohttp response double."""

    def __init__(
        self,
        payload: Any = None,
        *,
        status: int = 200,
        text: str | None = None,
        content_type: str = "application/json",
    ) -> None:
        self.status = status
        self.headers = {"Content-Type": content_type}
        self._text = text if text is not None else json.dumps(payload)

    async def text(self) -> str:
        return self._text

    async def json(self, content_type: str | None = None) -> Any:
        return json.loads(self._text)

    async def __aenter__(self) -> FakeResponse:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None


class FakeSession:
    """Queue based aiohttp ClientSession double."""

    def __init__(self, responses: list[FakeResponse]) -> None:
        self.responses = list(responses)
        self.requests: list[dict[str, Any]] = []

    def request(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        self.requests.append({"method": method, "url": url, **kwargs})
        return self.responses.pop(0)

    def post(self, url: str, **kwargs: Any) -> FakeResponse:
        self.requests.append({"method": "POST", "url": url, **kwargs})
        return self.responses.pop(0)


def _envelope(data: Any) -> FakeResponse:
    return FakeResponse({"code": 200, "message": "success", "data": data})


@pytest.mark.asyncio
async def test_open_api_request_uses_open_api_and_bearer_prefix() -> None:
    """Customer decision 2026-12-24: /openApi/** lives on open-api, header Bearer_."""
    session = FakeSession([_envelope({"plantId": "P1"})])
    client = FelicityApiClient(
        session,
        FelicityClientConfig(auth_mode=AUTH_MODE_LOGIN, access_token="token"),
    )

    data = await client.async_open_api_request("GET", "/openApi/plants/list")

    assert data == {"plantId": "P1"}
    request = session.requests[0]
    assert request["url"] == "https://open-api.felicitysolar.com/openApi/plants/list"
    assert request["headers"]["Authorization"] == "Bearer_token"
    assert "source" not in request["headers"]


@pytest.mark.asyncio
async def test_open_api_request_logs_failed_parameters_without_secrets(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A failed call logs its exact parameters for support, never credentials."""
    session = FakeSession(
        [
            FakeResponse(
                {
                    "code": 500,
                    "message": (
                        "Null pointer exception, please check the interface program"
                    ),
                }
            )
        ]
    )
    client = FelicityApiClient(
        session,
        FelicityClientConfig(
            auth_mode=AUTH_MODE_LOGIN,
            access_token="secret-token",
            node="EU",
            open_api_base_url="https://open-api-eu.felicitysolar.com",
            open_api_data_base_url="https://open-api-eu.felicitysolar.com",
        ),
    )

    with (
        caplog.at_level(
            logging.DEBUG, logger="custom_components.felicity_energy.api_cloud"
        ),
        pytest.raises(
            FelicityApiError,
            match="Null pointer exception, please check the interface program",
        ),
    ):
        await client.async_open_api_request(
            "POST",
            "/openApi/data/devicePowerData/01354820250000000001",
            params={"pageNum": "1"},
            json_body={"deviceSn": "01354820250000000001", "password": "top-secret"},
        )

    message = caplog.text
    assert (
        "method=POST url=https://open-api-eu.felicitysolar.com/openApi/data/"
        "devicePowerData/01354820250000000001" in message
    )
    assert "'Node': 'EU'" in message
    assert "'pageNum': '1'" in message
    assert "'deviceSn': '01354820250000000001'" in message
    assert "Null pointer exception, please check the interface program" in message
    assert "Bearer_<redacted>" in message
    assert "'password': '<redacted>'" in message
    assert "secret-token" not in message
    assert "top-secret" not in message


@pytest.mark.asyncio
async def test_open_api_request_passes_params_and_body() -> None:
    session = FakeSession([_envelope([])])
    client = FelicityApiClient(
        session,
        FelicityClientConfig(auth_mode=AUTH_MODE_LOGIN, access_token="token"),
    )

    await client.async_open_api_request(
        "POST",
        "/openApi/devices/list",
        params={"plantId": "P1"},
        json_body={"pageNum": 1},
    )

    request = session.requests[0]
    assert request["params"] == {"plantId": "P1"}
    assert request["json"] == {"pageNum": 1}
    assert request["headers"]["Content-Type"] == "application/json"


@pytest.mark.asyncio
async def test_open_api_request_maps_401_to_auth_error() -> None:
    session = FakeSession([FakeResponse(None, status=401, text="unauthorized")])
    client = FelicityApiClient(
        session,
        FelicityClientConfig(auth_mode=AUTH_MODE_LOGIN, access_token="token"),
    )

    with pytest.raises(FelicityAuthError):
        await client.async_open_api_request("GET", "/openApi/plants/list")


@pytest.mark.asyncio
async def test_open_api_request_maps_server_error() -> None:
    session = FakeSession([FakeResponse(None, status=503, text="maintenance")])
    client = FelicityApiClient(
        session,
        FelicityClientConfig(auth_mode=AUTH_MODE_LOGIN, access_token="token"),
    )

    with pytest.raises(FelicityConnectionError):
        await client.async_open_api_request("GET", "/openApi/plants/list")


def test_unwrap_envelope_treats_code_998_as_auth_error() -> None:
    """The Open API answers 200 with code 998 when the token is stale."""
    with pytest.raises(FelicityAuthError):
        _unwrap_envelope({"code": 998, "message": "Authentication failed", "data": {}})


def test_unwrap_envelope_keeps_plain_api_errors() -> None:
    with pytest.raises(FelicityApiError):
        _unwrap_envelope({"code": 500, "message": "boom", "data": {}})


def test_from_mapping_normalises_millisecond_expiry() -> None:
    """Entries written before the fix stored 13-digit values."""
    config = FelicityClientConfig.from_mapping(
        {
            "auth_mode": AUTH_MODE_LOGIN,
            "access_token": "token",
            "token_expires_at": 1795440375000,
        }
    )

    assert config.token_expires_at == 1795440375.0


def test_from_mapping_ignores_garbage_expiry() -> None:
    config = FelicityClientConfig.from_mapping(
        {
            "auth_mode": AUTH_MODE_LOGIN,
            "access_token": "token",
            "token_expires_at": "n/a",
        }
    )

    assert config.token_expires_at is None


def test_europe_node_resolves_to_the_eu_hosts() -> None:
    """The node decides both hosts: legacy ``/userlogin`` and ``/openApi/**``."""
    config = FelicityClientConfig.from_mapping(
        {
            "auth_mode": AUTH_MODE_LOGIN,
            "access_token": "token",
            "server": SERVER_EUROPE,
        }
    )

    assert config.api_base_url == EU_API_BASE_URL
    assert config.open_api_base_url == EU_OPEN_API_BASE_URL
    assert config.open_api_data_base_url == EU_OPEN_API_BASE_URL


def test_entry_without_a_node_keeps_the_international_hosts() -> None:
    """Entries written before the node selection must not change behaviour."""
    config = FelicityClientConfig.from_mapping(
        {"auth_mode": AUTH_MODE_LOGIN, "access_token": "token"}
    )

    assert config.api_base_url == "https://shine-api.felicitysolar.com"
    assert config.open_api_base_url == "https://open-api.felicitysolar.com"


def test_stored_urls_win_over_the_node() -> None:
    """A hand-edited entry keeps its explicit hosts."""
    config = FelicityClientConfig.from_mapping(
        {
            "auth_mode": AUTH_MODE_LOGIN,
            "access_token": "token",
            "server": SERVER_EUROPE,
            "api_base_url": "https://proxy.example/shine/",
            "open_api_base_url": "https://proxy.example/open/",
        }
    )

    assert config.api_base_url == "https://proxy.example/shine"
    assert config.open_api_base_url == "https://proxy.example/open"
    assert config.open_api_data_base_url == "https://proxy.example/open"


def test_legacy_stored_data_host_does_not_override_open_api() -> None:
    """Old entries with shine-api as data host switch to the open-api host."""
    config = FelicityClientConfig.from_mapping(
        {
            "auth_mode": AUTH_MODE_LOGIN,
            "access_token": "token",
            "server": SERVER_EUROPE,
            "open_api_base_url": EU_OPEN_API_BASE_URL,
            "open_api_data_base_url": EU_API_BASE_URL,
        }
    )

    assert config.open_api_data_base_url == EU_OPEN_API_BASE_URL


def test_same_account_on_two_nodes_is_two_entries() -> None:
    """Duplicate detection is per node: an e-mail may exist on both."""
    base = {"auth_mode": AUTH_MODE_LOGIN, "username": "Test@example.com"}
    international = account_fingerprint(
        AUTH_MODE_LOGIN, {**base, "server": SERVER_INTERNATIONAL}
    )
    europe = account_fingerprint(AUTH_MODE_LOGIN, {**base, "server": SERVER_EUROPE})

    assert international != europe


def test_to_epoch_seconds_normalises_milliseconds() -> None:
    """Felicity returns millisecond timestamps; they must become seconds."""
    assert _to_epoch_seconds(1795440375000) == 1795440375
    assert _to_epoch_seconds(1795440375) == 1795440375
    assert _to_epoch_seconds(0) is None
    assert _to_epoch_seconds(None) is None
    assert _to_epoch_seconds("garbage") is None


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        ({"code": 200, "data": {"value": 1}}, {"value": 1}),
        ({"code": 0, "data": [1]}, [1]),
        ({"success": True, "data": {"value": 2}}, {"value": 2}),
    ],
)
def test_unwrap_envelope(payload: dict[str, Any], expected: Any) -> None:
    assert _unwrap_envelope(payload) == expected


def test_unwrap_auth_error() -> None:
    with pytest.raises(FelicityAuthError):
        _unwrap_envelope({"code": 401, "message": "token expired"})


def test_unwrap_api_error() -> None:
    with pytest.raises(FelicityApiError):
        _unwrap_envelope({"code": 500, "message": "server error"})


def _login_client(session: FakeSession) -> FelicityApiClient:
    return FelicityApiClient(  # type: ignore[arg-type]
        session,
        FelicityClientConfig(
            auth_mode=AUTH_MODE_LOGIN,
            access_token="jwt",
            device_sn="SN1",
            plant_id="P1",
        ),
    )


def _warn_client(session: FakeSession) -> FelicityApiClient:
    return FelicityApiClient(  # type: ignore[arg-type]
        session,
        FelicityClientConfig(
            auth_mode=AUTH_MODE_LOGIN,
            access_token="jwt",
            device_sn="SN1",
            plant_id="P1",
        ),
    )


@pytest.mark.asyncio
async def test_client_builds_the_snapshot_from_the_open_api() -> None:
    """The poll consumes the five documented Open API records, nothing else."""
    session = FakeSession(_open_responses())
    client = _login_client(session)

    snapshot = await client.async_get_snapshot()

    assert snapshot.solar_power_w == 115.0
    assert snapshot.battery_power_w == -30.0
    assert snapshot.grid_power_w == 999.0
    assert snapshot.open_grid_power_w == 999.0
    assert snapshot.battery_soc == 55.0
    assert snapshot.open_battery_soc == 55.0
    assert snapshot.home_power_w == 500.0
    assert snapshot.device_sn == "SN1"
    assert snapshot.source == "open_api"
    # Diagnostics come from deviceDataBasic / deviceSetting.
    assert snapshot.collector_sn == "COL-1"
    assert snapshot.device_status == "normal"
    assert snapshot.device_model == "IVGM-5K"
    assert snapshot.operated_mode == 2
    assert snapshot.grid_auto_start_charge_soc == 20.0
    assert snapshot.grid_auto_exit_charge_soc == 80.0
    assert snapshot.gen_auto_start_charge_soc == 30.0
    assert snapshot.gen_auto_exit_charge_soc == 90.0
    assert snapshot.battery_max_charged_current == 50.0
    assert snapshot.battery_max_discharge_current == 45.0
    # workMode and the timestamp come from deviceDataHistory (vendor 2026-12-09).
    assert snapshot.last_reported == datetime(2026, 11, 12, 9, 40)
    assert client.resolved_device_sn == "SN1"
    assert [request["url"].rsplit("/", 2)[-2] for request in session.requests] == [
        "devicePowerData",
        "deviceDataBasic",
        "deviceSetting",
        "deviceDataHistory",
        "deviceDataWarn",
    ]
    assert session.requests[0]["headers"]["Authorization"] == "Bearer_jwt"
    assert session.requests[0]["headers"]["Node"] == "INT"


@pytest.mark.asyncio
async def test_client_uses_ct_power_when_grid_power_is_zero() -> None:
    """Customer answer of 2026-11-11: ctPower replaces a zero gridPower."""
    ct_power = {**REAL_DEVICE_POWER, "gridPower": "0", "ctPower": "2500"}
    session = FakeSession([_envelope(ct_power), *_open_responses()[1:]])
    client = _login_client(session)

    snapshot = await client.async_get_snapshot()

    assert snapshot.grid_power_w == 2500.0
    assert snapshot.open_grid_power_w == 2500.0


@pytest.mark.asyncio
async def test_grid_sign_option_inverts_only_the_displayed_value() -> None:
    session = FakeSession(_open_responses())
    client = FelicityApiClient(  # type: ignore[arg-type]
        session,
        FelicityClientConfig(
            auth_mode=AUTH_MODE_LOGIN,
            access_token="jwt",
            device_sn="SN1",
            plant_id="P1",
            grid_power_sign=GRID_SIGN_POSITIVE_EXPORT,
        ),
    )

    snapshot = await client.async_get_snapshot()

    assert snapshot.grid_power_w == -999.0
    assert snapshot.open_grid_power_w == 999.0
    # The physical channels keep the specification sign.
    assert snapshot.grid_import_power_w == 999.0
    assert snapshot.grid_export_power_w == 0.0


@pytest.mark.asyncio
async def test_demo_client_applies_the_grid_sign_option() -> None:
    """The demo client mirrors the display option like the cloud path."""
    client = DemoFelicityApiClient(grid_power_sign=GRID_SIGN_POSITIVE_EXPORT)

    snapshot = await client.async_get_snapshot()

    assert snapshot.grid_power_w == -snapshot.open_grid_power_w


@pytest.mark.asyncio
async def test_client_without_any_values_raises_no_data() -> None:
    """A record with only nulls is "no data", not a snapshot full of zeros."""
    empty_power = {
        "deviceSn": "SN1",
        "pvPower": None,
        "emsPower": None,
        "gridPower": None,
        "ctPower": None,
        "meterPower": None,
    }
    session = FakeSession([_envelope(empty_power), *_open_responses()[1:]])
    client = _login_client(session)

    with pytest.raises(FelicityNoDataError) as err:
        await client.async_get_snapshot()

    assert not isinstance(err.value, FelicityOpenApiDisabledError)


@pytest.mark.asyncio
async def test_denied_power_endpoint_is_no_data_not_a_reauth_loop() -> None:
    """An account without Open API access must not start a reauth loop."""
    session = FakeSession([FakeResponse({"code": 998, "message": "no permission"})])

    client = _login_client(session)

    with pytest.raises(FelicityOpenApiDisabledError):
        await client.async_get_snapshot()


@pytest.mark.asyncio
async def test_missing_diagnostics_keep_the_live_values() -> None:
    """A denied deviceDataBasic leaves the diagnostics unknown, not the poll."""
    session = FakeSession(
        [
            _envelope(REAL_DEVICE_POWER),
            FakeResponse({"code": 998, "message": "no permission"}),
            _envelope(REAL_DEVICE_SETTING),
            _envelope(HISTORY_EVENTS),
            _envelope([]),
        ]
    )
    client = _login_client(session)

    snapshot = await client.async_get_snapshot()

    assert snapshot.solar_power_w == 115.0
    assert snapshot.collector_sn is None
    assert snapshot.device_model is None


async def test_rejected_data_token_is_no_data_without_a_reauth_loop() -> None:
    """A 401 on the only data path degrades; the refresh path owns reauth."""
    session = FakeSession([FakeResponse(None, status=401, text="unauthorized")])
    config = FelicityClientConfig(
        auth_mode=AUTH_MODE_LOGIN,
        access_token="expired",
        device_sn="SN1",
    )
    client = FelicityApiClient(session, config)  # type: ignore[arg-type]

    with pytest.raises(FelicityOpenApiDisabledError):
        await client.async_get_snapshot()


@pytest.mark.asyncio
async def test_client_maps_server_error_to_connection_error() -> None:
    session = FakeSession([FakeResponse(None, status=503, text="maintenance")])
    config = FelicityClientConfig(
        auth_mode=AUTH_MODE_LOGIN,
        access_token="jwt",
        device_sn="SN1",
    )
    client = FelicityApiClient(session, config)  # type: ignore[arg-type]

    with pytest.raises(FelicityConnectionError):
        await client.async_get_snapshot()


def test_factory_returns_the_demo_client_only_for_demo_mode() -> None:
    session = FakeSession([])
    client = create_api_client(
        session,  # type: ignore[arg-type]
        FelicityClientConfig(auth_mode=AUTH_MODE_DEMO),
    )
    assert isinstance(client, DemoFelicityApiClient)


def test_factory_never_falls_back_for_broken_credentials() -> None:
    session = FakeSession([])
    client = create_api_client(
        session,  # type: ignore[arg-type]
        FelicityClientConfig(auth_mode=AUTH_MODE_LOGIN, access_token="bad"),
    )
    assert isinstance(client, FelicityApiClient)


@pytest.mark.asyncio
async def test_demo_client_is_physically_plausible() -> None:
    moment = datetime(2026, 6, 21, 12, 0, tzinfo=UTC)
    client = DemoFelicityApiClient(time_source=lambda: moment)
    first = await client.async_get_snapshot()
    second = await client.async_get_snapshot()

    assert first.source == "demo"
    assert 0 < first.solar_power_w < 6000
    assert 20 <= first.battery_soc <= 100
    assert first.grid_power_w is not None
    assert second.last_reported == moment + timedelta(seconds=0)
    assert client.resolved_device_sn == "DEMO-FELICITY-0001"


@pytest.mark.asyncio
async def test_demo_open_api_methods_match_the_snapshot() -> None:
    """The demo client (PR environment) serves the three Open API records."""
    moment = datetime(2026, 6, 21, 12, 0, tzinfo=UTC)
    client = DemoFelicityApiClient(time_source=lambda: moment)

    snapshot = await client.async_get_snapshot()
    power = await client.async_get_device_power("DEMO-FELICITY-0001")
    basic = await client.async_get_device_basic("DEMO-FELICITY-0001")
    setting = await client.async_get_device_setting("DEMO-FELICITY-0001")

    assert power.pv_power_w == snapshot.solar_power_w
    assert power.battery_soc == snapshot.battery_soc == snapshot.open_battery_soc
    assert power.grid_power_w == snapshot.grid_power_w == snapshot.open_grid_power_w
    assert basic is not None
    assert basic.collector_sn == snapshot.collector_sn == "DEMO-COLLECTOR-001"
    assert basic.status == snapshot.device_status == "normal"
    assert setting.operated_mode == snapshot.operated_mode == 2
    assert setting.battery_max_charged_current == snapshot.battery_max_charged_current


@pytest.mark.asyncio
async def test_demo_open_api_getters_simulate_on_demand() -> None:
    """A getter called before the first snapshot runs the simulation once."""
    moment = datetime(2026, 6, 21, 12, 0, tzinfo=UTC)
    client = DemoFelicityApiClient(time_source=lambda: moment)

    power = await client.async_get_device_power("DEMO-FELICITY-0001")
    basic = await client.async_get_device_basic("DEMO-FELICITY-0001")
    setting = await client.async_get_device_setting("DEMO-FELICITY-0001")

    assert power.pv_power_w is not None
    assert basic is not None and basic.device_sn == "DEMO-FELICITY-0001"
    assert setting.operated_mode == 2


# ---------------------------------------------------------------------------
# Token refresh
# ---------------------------------------------------------------------------

_REFRESH_RESPONSE = {
    "code": 200,
    "message": "success",
    "data": {
        "token": "new-access-token",
        "refreshToken": "new-refresh-token",
        "tokenExpireTime": 9_999_999_999_000,  # milliseconds
    },
}

# Use a time_source that is safely within the new token's validity window
# tokenExpireTime/1000 - TOKEN_REFRESH_MARGIN = 9_999_999_999 - 60
_EXPIRING_TIME: float = 100.0  # past original expires_at=1, before refresh window


@pytest.mark.asyncio
async def test_token_refresh_updates_tokens_and_calls_callback() -> None:
    """Successful refresh updates internal tokens and calls token_update_cb."""
    received: list[Any] = []

    session = FakeSession(
        [
            FakeResponse(_REFRESH_RESPONSE),
            *_open_responses(),
        ]
    )
    config = FelicityClientConfig(
        auth_mode=AUTH_MODE_LOGIN,
        access_token="expiring-token",
        refresh_token="old-refresh",
        token_expires_at=1,  # epoch — already expiring
        device_sn="SN1",
        plant_id="P1",
    )
    client = FelicityApiClient(
        session,  # type: ignore[arg-type]
        config,
        token_update_cb=lambda t: received.append(t),
        time_source=lambda: _EXPIRING_TIME,
    )

    snapshot = await client.async_get_snapshot()

    assert snapshot.solar_power_w == 115.0  # Open API primary source
    assert len(received) == 1
    assert received[0].access_token == "new-access-token"
    assert received[0].refresh_token == "new-refresh-token"
    assert received[0].expires_at == 9_999_999_999  # ms normalised to seconds
    refresh_urls = [
        request["url"]
        for request in session.requests
        if "/openApi/sec/refreshToken" in request["url"]
    ]
    assert refresh_urls and refresh_urls[0].startswith(
        "https://open-api.felicitysolar.com/"
    )
    # Verify the new token was used for the data request
    assert session.requests[1]["headers"]["Authorization"] == "Bearer_new-access-token"
    # The refresh call itself carries the documented language header.
    refresh_request = next(
        request
        for request in session.requests
        if "/openApi/sec/refreshToken" in request["url"]
    )
    assert refresh_request["headers"]["Lang"] == "en_US"
    assert refresh_request["headers"]["X-User-Permission"] == "HomeAssistant"


@pytest.mark.asyncio
async def test_token_refresh_failure_raises_auth_error() -> None:
    """A 401 on the refresh endpoint raises FelicityAuthError."""
    session = FakeSession([FakeResponse(None, status=401, text="unauthorized")])
    config = FelicityClientConfig(
        auth_mode=AUTH_MODE_LOGIN,
        access_token="expiring",
        refresh_token="bad-refresh",
        token_expires_at=1,
        device_sn="SN1",
    )
    client = FelicityApiClient(
        session,  # type: ignore[arg-type]
        config,
        time_source=lambda: _EXPIRING_TIME,
    )

    with pytest.raises(FelicityAuthError):
        await client.async_get_snapshot()


@pytest.mark.asyncio
async def test_no_refresh_token_skips_refresh_and_uses_existing() -> None:
    """Without a refresh token the existing access token is used as-is."""
    session = FakeSession(
        [
            *_open_responses(),
        ]
    )
    config = FelicityClientConfig(
        auth_mode=AUTH_MODE_LOGIN,
        access_token="still-valid",
        refresh_token=None,
        token_expires_at=1,  # expiring, but no refresh token
        device_sn="SN1",
        plant_id="P1",
    )
    client = FelicityApiClient(
        session,  # type: ignore[arg-type]
        config,
        time_source=lambda: _EXPIRING_TIME,
    )

    snapshot = await client.async_get_snapshot()

    assert snapshot.solar_power_w == 115.0  # Open API primary source
    assert session.requests[0]["headers"]["Authorization"] == "Bearer_still-valid"


@pytest.mark.asyncio
async def test_refresh_with_only_a_refresh_token() -> None:
    """A migrated entry may store no access token but a usable refresh token."""
    session = FakeSession([FakeResponse(_REFRESH_RESPONSE)])
    client = FelicityApiClient(
        session,
        FelicityClientConfig(
            auth_mode=AUTH_MODE_LOGIN,
            refresh_token="only-refresh-token",
        ),
    )

    token = await client._async_ensure_token()

    assert token == "new-access-token"
    assert session.requests[0]["url"].endswith("/openApi/sec/refreshToken")


@pytest.mark.asyncio
async def test_refresh_server_error_is_not_an_auth_error() -> None:
    session = FakeSession([FakeResponse(None, status=503, text="down")])
    client = FelicityApiClient(
        session,
        FelicityClientConfig(
            auth_mode=AUTH_MODE_LOGIN,
            access_token="expired",
            device_sn="SN1",
            refresh_token="refresh",
            token_expires_at=1.0,
        ),
    )

    with pytest.raises(FelicityConnectionError):
        await client.async_get_snapshot()


@pytest.mark.asyncio
async def test_refresh_rate_limit_is_an_api_error() -> None:
    session = FakeSession([FakeResponse(None, status=429, text="slow down")])
    client = FelicityApiClient(
        session,
        FelicityClientConfig(
            auth_mode=AUTH_MODE_LOGIN,
            access_token="expired",
            device_sn="SN1",
            refresh_token="refresh",
            token_expires_at=1.0,
        ),
    )

    with pytest.raises(FelicityApiError):
        await client.async_get_snapshot()


def test_history_work_mode_number_is_labelled() -> None:
    """``dataList.workMode`` is the documented running state (vendor 2026-12-09)."""
    temps = parse_device_history(history_records({"dataList": [{"workMode": "5"}]}))

    assert temps is not None
    assert temps.work_mode == "Line Mode"


def test_history_work_mode_label_wins() -> None:
    payload = {"dataList": [{"workModeStr": "Zero Export To CT", "workMode": "5"}]}

    assert (
        parse_device_history(history_records(payload)).work_mode == "Zero Export To CT"
    )


def test_unknown_work_mode_stays_unknown() -> None:
    """A code outside the vendor table must not become a made-up label."""
    payload = {"dataList": [{"workMode": "99"}]}

    assert parse_device_history(history_records(payload)).work_mode is None


async def test_snapshot_carries_the_device_warnings() -> None:
    """The deviceDataWarn events ride along in the snapshot (open faults)."""
    session = FakeSession(
        [
            *_open_responses(WARN_EVENTS),
        ]
    )

    snapshot = await _warn_client(session).async_get_snapshot()

    assert snapshot.warnings_available is True
    assert [warn.name for warn in snapshot.warnings] == ["Meter comm fail"]
    assert snapshot.warnings[0].kind == "F"
    assert any("/deviceDataWarn/SN1" in req["url"] for req in session.requests)


@pytest.mark.asyncio
async def test_warning_endpoint_denial_is_not_a_fault_free_result() -> None:
    """An account without Open API access must not look like "no fault"."""
    session = FakeSession(
        [
            _envelope(REAL_DEVICE_POWER),
            _envelope(REAL_DEVICE_BASIC),
            _envelope(REAL_DEVICE_SETTING),
            FakeResponse(None, status=401),
            _envelope(HISTORY_EVENTS),
        ]
    )

    snapshot = await _warn_client(session).async_get_snapshot()

    assert snapshot.warnings == ()
    assert snapshot.warnings_available is False


@pytest.mark.asyncio
async def test_warning_answer_without_a_list_stays_unknown() -> None:
    """A 200 with an unexpected body must not become "no fault"."""
    session = FakeSession(
        [
            _envelope(REAL_DEVICE_POWER),
            _envelope(REAL_DEVICE_BASIC),
            _envelope(REAL_DEVICE_SETTING),
            _envelope({"unexpected": "shape"}),
            _envelope(HISTORY_EVENTS),
        ]
    )

    snapshot = await _warn_client(session).async_get_snapshot()

    assert snapshot.warnings == ()
    assert snapshot.warnings_available is False


@pytest.mark.asyncio
async def test_warning_endpoint_timeout_fails_the_poll() -> None:
    """Transient failures fail the poll instead of faking "no fault"."""
    session = FakeSession(
        [
            _envelope(REAL_DEVICE_POWER),
            _envelope(REAL_DEVICE_BASIC),
            _envelope(REAL_DEVICE_SETTING),
            FakeResponse(None, status=503),
        ]
    )

    with pytest.raises(FelicityConnectionError):
        await _warn_client(session).async_get_snapshot()


@pytest.mark.asyncio
async def test_snapshot_carries_the_history_temperatures() -> None:
    """The newest history record feeds the four diagnostic temperatures."""
    session = FakeSession(
        [
            *_open_responses(),
        ]
    )

    snapshot = await _warn_client(session).async_get_snapshot()

    assert snapshot.heat_sink_temp_c == 28.3
    assert snapshot.ambient_temp_c == 26.6
    assert any("/deviceDataHistory/SN1" in req["url"] for req in session.requests)


@pytest.mark.asyncio
async def test_history_requests_only_the_latest_record() -> None:
    """The API sorts newest first; pageSize=1 is the fast path.

    Measured live 2026-11-16: 300 records took ~9 s, one record ~0.2 s.
    """
    session = FakeSession(
        [
            _envelope(
                {
                    "dataList": [
                        {
                            "deviceDataTime": "2026-11-16 08:05:00",
                            "tempMax": "48.5",
                        }
                    ],
                }
            )
        ]
    )

    temps = await _warn_client(session).async_get_device_temperature("SN1")

    assert temps is not None
    assert temps.heat_sink_c == 48.5
    assert len(session.requests) == 1
    assert session.requests[0]["params"]["pageSize"] == "1"


@pytest.mark.asyncio
async def test_history_query_uses_the_plant_local_time() -> None:
    """``dateStr`` must follow the hardware zone, not the server clock."""
    from datetime import datetime, timedelta, timezone

    session = FakeSession(
        [
            _envelope({"dataList": [{"deviceSn": "SN1", "timeZone": "UTC+08:00"}]}),
            _envelope({"dataList": [{"deviceSn": "SN1", "tempMax": "31"}]}),
        ]
    )
    config = FelicityClientConfig(
        auth_mode=AUTH_MODE_LOGIN,
        access_token="jwt-token",
        device_sn="SN1",
        plant_id="PLANT1",
    )
    client = FelicityApiClient(session, config)  # type: ignore[arg-type]

    await client.async_prime_plant_time_zone("PLANT1")
    before = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H")
    temps = await client.async_get_device_temperature("SN1", plant_id="PLANT1")
    after = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H")

    assert temps is not None
    date_str = session.requests[-1]["params"]["dateStr"]
    assert date_str[:13] in (before, after)
    assert temps.last_reported is None


def test_device_selection_skips_battery_packs() -> None:
    """Live 2026-12-09: batteries share the inverter's deviceRole."""
    from custom_components.felicity_energy.api_cloud import _select_open_api_device
    from custom_components.felicity_energy.open_api import OpenApiDevice

    records = [
        OpenApiDevice(device_sn="B1", device_type="BP", model="FHU48100-M"),
        OpenApiDevice(device_sn="I1", device_type="INV", model="T-REX-50KHP3G01"),
        OpenApiDevice(device_sn="B2", device_type="BP", model="FLH48100UCG3"),
    ]

    selected = _select_open_api_device(records)

    assert selected is not None
    assert selected.device_sn == "I1"


def test_device_selection_never_falls_back_to_a_battery() -> None:
    """Without any recognisable inverter the plant is not offered at all."""
    from custom_components.felicity_energy.api_cloud import _select_open_api_device
    from custom_components.felicity_energy.open_api import OpenApiDevice

    records = [
        OpenApiDevice(device_sn="B1", device_type="BP", model="FHU48100-M"),
        OpenApiDevice(device_sn="B2", device_type="BP", model="FLH48100UCG3"),
    ]

    assert _select_open_api_device(records) is None


def test_device_selection_keeps_a_plant_with_several_standalone_inverters() -> None:
    """Customer plant 2026-12-14: five independent inverters, no master marker."""
    from custom_components.felicity_energy.api_cloud import _select_open_api_device
    from custom_components.felicity_energy.open_api import DeviceRole, OpenApiDevice

    records = [
        OpenApiDevice(device_sn="INV-C", device_type="INV", role=DeviceRole.STANDALONE),
        OpenApiDevice(device_sn="INV-A", device_type="INV", role=DeviceRole.STANDALONE),
        OpenApiDevice(device_sn="INV-B", device_type="INV", role=DeviceRole.STANDALONE),
        OpenApiDevice(device_sn="BAT-1", device_type="BP", role=DeviceRole.STANDALONE),
    ]

    selected = _select_open_api_device(records)

    # Deterministic: the first serial number, so the plant stays visible.
    assert selected is not None
    assert selected.device_sn == "INV-A"


def test_device_selection_takes_the_master_of_a_parallel_group() -> None:
    from custom_components.felicity_energy.api_cloud import _select_open_api_device
    from custom_components.felicity_energy.open_api import DeviceRole, OpenApiDevice

    records = [
        OpenApiDevice(device_sn="S1", device_type="INV", role=DeviceRole.SLAVE),
        OpenApiDevice(device_sn="M1", device_type="INV", role=DeviceRole.MASTER),
        OpenApiDevice(device_sn="B1", device_type="BP", role=DeviceRole.STANDALONE),
    ]

    selected = _select_open_api_device(records)

    assert selected is not None
    assert selected.device_sn == "M1"


def test_plant_candidate_counts_devices_and_marks_master_slave() -> None:
    """The selection list names the real plant size from ``devices/list``."""
    from custom_components.felicity_energy.api_cloud import _plant_candidate
    from custom_components.felicity_energy.open_api import DeviceRole, OpenApiDevice

    records = [
        OpenApiDevice(device_sn="M1", device_type="INV", role=DeviceRole.MASTER),
        OpenApiDevice(device_sn="S1", device_type="INV", role=DeviceRole.SLAVE),
        OpenApiDevice(device_sn="S2", device_type="INV", role=DeviceRole.SLAVE),
        OpenApiDevice(device_sn="B1", device_type="BP", role=DeviceRole.SLAVE),
    ]

    candidate = _plant_candidate("P1", "canteen", records[0], records)

    assert candidate.device_count == 4
    assert candidate.is_parallel is True
    assert candidate.label.startswith("canteen · 4x master/slave")
    assert [device.device_sn for device in candidate.devices] == [
        "M1",
        "S1",
        "S2",
        "B1",
    ]
    assert [device.role for device in candidate.devices] == [
        DeviceRole.MASTER,
        DeviceRole.SLAVE,
        DeviceRole.SLAVE,
        DeviceRole.SLAVE,
    ]
    assert [device.device_type for device in candidate.devices] == [
        "INV",
        "INV",
        "INV",
        "BP",
    ]


def test_plant_candidate_without_records_keeps_one_device() -> None:
    """A candidate built from one device never invents a plant size."""
    from custom_components.felicity_energy.api_cloud import _plant_candidate
    from custom_components.felicity_energy.open_api import DeviceRole, OpenApiDevice

    device = OpenApiDevice(
        device_sn="M1",
        device_type="INV",
        model="T-REX-50KHP3G01",
        role=DeviceRole.STANDALONE,
    )

    candidate = _plant_candidate("P1", "Home", device)

    assert candidate.device_count == 1
    assert candidate.is_parallel is False
    assert candidate.label == "Home · T-REX-50KHP3G01 · M1"
    assert candidate.devices == ()


def test_plant_candidate_marks_two_inverters_as_parallel_without_slaves() -> None:
    """Two masters in a parallel group carry no slave record at all."""
    from custom_components.felicity_energy.api_cloud import _plant_candidate
    from custom_components.felicity_energy.open_api import DeviceRole, OpenApiDevice

    records = [
        OpenApiDevice(device_sn="M1", device_type="INV", role=DeviceRole.MASTER),
        OpenApiDevice(device_sn="M2", device_type="INV", role=DeviceRole.MASTER),
    ]

    candidate = _plant_candidate("P1", "Shop", records[0], records)

    assert candidate.device_count == 2
    assert candidate.is_parallel is True


def test_data_requests_carry_the_node_header() -> None:
    """The cloud resolves accounts per node; every call names its node."""
    international = FelicityClientConfig.from_mapping({"auth_mode": AUTH_MODE_LOGIN})
    europe = FelicityClientConfig.from_mapping(
        {"auth_mode": AUTH_MODE_LOGIN, "server": SERVER_EUROPE}
    )

    assert international.node == "INT"
    assert europe.node == "EU"


@pytest.mark.asyncio
async def test_node_header_is_sent_with_the_data_calls() -> None:
    session = FakeSession([_envelope({"plantId": "P1"})])
    client = FelicityApiClient(
        session,
        FelicityClientConfig.from_mapping(
            {
                "auth_mode": AUTH_MODE_LOGIN,
                "access_token": "token",
                "server": SERVER_EUROPE,
            }
        ),
    )

    await client.async_open_api_request("GET", "/openApi/plants/list")

    assert session.requests[0]["headers"]["Node"] == "EU"


def test_open_api_data_host_defaults_to_open_api() -> None:
    """All /openApi/** calls use the node's open-api host by default."""
    config = FelicityClientConfig(
        auth_mode=AUTH_MODE_LOGIN,
        access_token="token",
        open_api_data_base_url="https://open-api.felicitysolar.com",
    )

    assert config.open_api_data_base_url == "https://open-api.felicitysolar.com"
    assert (
        FelicityClientConfig(auth_mode=AUTH_MODE_LOGIN).open_api_data_base_url
        == "https://open-api.felicitysolar.com"
    )
