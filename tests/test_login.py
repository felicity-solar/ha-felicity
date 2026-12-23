"""Login error mapping for ``POST /openApi/sec/login``.

Felicity withdrew ``POST /userlogin`` on 2026-12-08 ("due to interface security
concerns … roll back to the initial version"), so the login is a single call
again: the RSA-encrypted password goes straight to ``/openApi/sec/login`` on the
``open-api`` host of the node.

The cloud answers HTTP 200 in both directions. A rejected login carries a
business code (1002001 unknown user, 1002006 wrong password, 2002006 validation,
10010027 RSA ciphertext error) and the reason in ``message``/``data``. The config
flow can only show the right message when those envelopes become
``FelicityAuthError`` (``invalid_auth``) instead of ``FelicityApiError``
(``api_error``) — and when the client-generation refusal becomes its own type.
"""

from __future__ import annotations

import json
import logging
from typing import Any

import pytest

from custom_components.felicity_energy.api_cloud import (
    FelicityApiError,
    FelicityAuthError,
    FelicityClientUpgradeRequired,
    FelicityConnectionError,
    async_login,
)

LOGIN_URL = "https://open-api.felicitysolar.com/openApi/sec/login"
EU_LOGIN_URL = "https://open-api-eu.felicitysolar.com/openApi/sec/login"


class FakeResponse:
    """Minimal aiohttp response double."""

    def __init__(self, payload: Any, status: int = 200, *, text: str | None = None):
        self._payload = payload
        self._text = text
        self.status = status

    async def text(self) -> str:
        if self._text is not None:
            return self._text
        return json.dumps(self._payload)

    async def __aenter__(self) -> FakeResponse:
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None


class FakeSession:
    """Answer the login call; record URL and keyword arguments."""

    def __init__(self, *responses: FakeResponse) -> None:
        self._responses = list(responses)
        self.urls: list[str] = []
        self.requests: list[dict[str, Any]] = []

    def post(self, url: str, **kwargs: Any) -> FakeResponse:
        self.urls.append(url)
        self.requests.append({"url": url, **kwargs})
        if not self._responses:
            raise AssertionError(f"unexpected request to {url}")
        return self._responses.pop(0)


def _error_envelope(code: int, message: str, data: Any) -> FakeResponse:
    return FakeResponse({"code": code, "message": message, "data": data})


TOKEN_DATA = {
    "token": "Bearer_access-token",
    "tokenExpireTime": "1700000000000",
    "refreshToken": "Bearer_refresh-token",
    "refTokenExpireTime": "1800000000000",
}


def _ok() -> FakeResponse:
    return FakeResponse({"code": 200, "message": "Success", "data": dict(TOKEN_DATA)})


CREDENTIALS = {"username": "user@example.com", "password": "correct-horse"}


def _log_text(caplog: pytest.LogCaptureFixture) -> str:
    return "\n".join(record.getMessage() for record in caplog.records)


# -- success -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_login_posts_the_encrypted_password_to_the_open_api() -> None:
    """One call, open-api host, RSA ciphertext instead of the password."""
    session = FakeSession(_ok())

    result = await async_login(session, **CREDENTIALS)

    assert session.urls == [LOGIN_URL]
    payload = session.requests[0]["json"]
    assert payload["userName"] == CREDENTIALS["username"]
    assert payload["password"] != CREDENTIALS["password"]
    assert CREDENTIALS["password"] not in json.dumps(payload)
    # The Felicity key is 512 bit -> PKCS#1 v1.5 -> 64 bytes -> 88 base64 chars.
    assert len(payload["password"]) == 88
    assert result.access_token == "Bearer_access-token"
    assert result.refresh_token == "Bearer_refresh-token"
    assert result.token_expires_at == 1700000000
    assert result.ref_token_expires_at == 1800000000


@pytest.mark.asyncio
async def test_login_uses_the_node_host_and_header() -> None:
    session = FakeSession(_ok())

    await async_login(
        session,
        open_api_base_url="https://open-api-eu.felicitysolar.com",
        node="EU",
        **CREDENTIALS,
    )

    assert session.urls == [EU_LOGIN_URL]
    assert session.requests[0]["headers"]["Node"] == "EU"


@pytest.mark.asyncio
async def test_login_defaults_to_the_international_node() -> None:
    session = FakeSession(_ok())

    await async_login(session, **CREDENTIALS)

    assert session.requests[0]["headers"]["Node"] == "INT"
    assert session.requests[0]["headers"]["Lang"] == "en_US"
    assert session.requests[0]["headers"]["X-User-Permission"] == "HomeAssistant"


@pytest.mark.asyncio
async def test_token_prefix_is_not_duplicated() -> None:
    """The cloud delivers ``Bearer_<jwt>``; the client must not add a second one."""
    session = FakeSession(_ok())

    result = await async_login(session, **CREDENTIALS)

    assert result.access_token.count("Bearer_") == 1


# -- credential errors -------------------------------------------------------


@pytest.mark.asyncio
async def test_wrong_password_is_an_auth_error(caplog) -> None:
    """Code 1002006 with a string `data` used to end in "Unexpected data format"."""
    caplog.set_level(logging.DEBUG)
    session = FakeSession(_error_envelope(1002006, "Wrong password", "Wrong password"))

    with pytest.raises(FelicityAuthError, match="Wrong password"):
        await async_login(session, **CREDENTIALS)

    assert session.urls == [LOGIN_URL]
    logged = _log_text(caplog)
    assert "1002006" in logged and "Wrong password" in logged
    # The agreed contract: credentials never reach the log.
    assert CREDENTIALS["password"] not in logged
    assert CREDENTIALS["username"] not in logged


@pytest.mark.asyncio
async def test_unknown_user_is_an_auth_error() -> None:
    session = FakeSession(
        _error_envelope(1002001, "User does not exist", "User does not exist")
    )

    with pytest.raises(FelicityAuthError, match="User does not exist"):
        await async_login(session, **CREDENTIALS)


@pytest.mark.asyncio
async def test_wrong_password_with_a_longer_code_is_an_auth_error() -> None:
    """The cloud answered 10020061 after repeated wrong passwords (2026-11-11)."""
    session = FakeSession(_error_envelope(10020061, "Wrong password", "Wrong password"))

    with pytest.raises(FelicityAuthError, match="Wrong password"):
        await async_login(session, **CREDENTIALS)


@pytest.mark.asyncio
async def test_validation_envelope_with_dict_data_is_an_auth_error() -> None:
    """Empty credentials answer 2002006 with an empty data object."""
    session = FakeSession(_error_envelope(2002006, "password: must not be null", {}))

    with pytest.raises(FelicityAuthError, match="must not be null"):
        await async_login(session, username="user@example.com", password="")


@pytest.mark.asyncio
async def test_unknown_code_with_a_credential_message_is_an_auth_error() -> None:
    """A new code must not turn "Wrong password" back into an API error."""
    session = FakeSession(_error_envelope(999999, "Password expired", {}))

    with pytest.raises(FelicityAuthError, match="Password expired"):
        await async_login(session, **CREDENTIALS)


@pytest.mark.asyncio
async def test_success_false_is_an_auth_error() -> None:
    session = FakeSession(
        FakeResponse({"success": False, "message": "Credentials rejected"})
    )

    with pytest.raises(FelicityAuthError, match="Credentials rejected"):
        await async_login(session, **CREDENTIALS)


@pytest.mark.asyncio
async def test_reason_in_data_only_is_still_an_auth_error() -> None:
    """A future code whose text only sits in `data` must not become api_error."""
    session = FakeSession(FakeResponse({"code": 1002006, "data": "Wrong password"}))

    with pytest.raises(FelicityAuthError, match="Wrong password"):
        await async_login(session, **CREDENTIALS)


@pytest.mark.asyncio
async def test_reason_in_msg_is_understood() -> None:
    session = FakeSession(FakeResponse({"code": 1002006, "msg": "Wrong password"}))

    with pytest.raises(FelicityAuthError, match="Wrong password"):
        await async_login(session, **CREDENTIALS)


@pytest.mark.asyncio
async def test_overlapping_secrets_are_fully_redacted(caplog) -> None:
    """A message that echoes credentials must not leak them into the log."""
    caplog.set_level(logging.DEBUG)
    secret = "Sup3rSecret!"
    session = FakeSession(
        _error_envelope(1002006, f"Wrong password for {secret}: {secret}", {})
    )

    with pytest.raises(FelicityAuthError):
        await async_login(session, username="user@example.com", password=secret)

    logged = _log_text(caplog)
    assert secret not in logged


def test_redaction_strips_the_longer_secret_first() -> None:
    """``abc123`` must not be cut to ``***123`` by the shorter ``abc``."""
    from custom_components.felicity_energy.api_cloud import _redact

    assert _redact("value abc123 here", ("abc", "abc123")) == "value *** here"


@pytest.mark.asyncio
async def test_success_false_without_code_or_message_is_an_auth_error() -> None:
    session = FakeSession(FakeResponse({"success": False}))

    with pytest.raises(FelicityAuthError):
        await async_login(session, **CREDENTIALS)


@pytest.mark.asyncio
async def test_success_false_with_a_credential_code_is_an_auth_error() -> None:
    session = FakeSession(FakeResponse({"success": False, "code": 1002006}))

    with pytest.raises(FelicityAuthError):
        await async_login(session, **CREDENTIALS)


# -- server-side errors ------------------------------------------------------


@pytest.mark.asyncio
async def test_success_false_with_a_server_code_stays_an_api_error() -> None:
    session = FakeSession(FakeResponse({"success": False, "code": 500000}))

    with pytest.raises(FelicityApiError):
        await async_login(session, **CREDENTIALS)


@pytest.mark.asyncio
async def test_server_side_business_error_stays_an_api_error() -> None:
    session = FakeSession(_error_envelope(500000, "System busy", {}))

    with pytest.raises(FelicityApiError, match="System busy"):
        await async_login(session, **CREDENTIALS)


@pytest.mark.asyncio
async def test_server_message_with_login_wording_is_not_a_credential_error() -> None:
    """Wording alone must not turn a server fault into invalid_auth."""
    session = FakeSession(_error_envelope(500000, "login failed", {}))

    with pytest.raises(FelicityApiError):
        await async_login(session, **CREDENTIALS)


@pytest.mark.asyncio
async def test_echoed_credentials_are_redacted(caplog) -> None:
    caplog.set_level(logging.DEBUG)
    session = FakeSession(
        _error_envelope(500000, f"System busy for {CREDENTIALS['username']}", {})
    )

    with pytest.raises(FelicityApiError):
        await async_login(session, **CREDENTIALS)

    assert CREDENTIALS["username"] not in _log_text(caplog)


@pytest.mark.asyncio
async def test_non_json_login_answer_is_still_an_api_error() -> None:
    session = FakeSession(FakeResponse(None, text="<html>gateway</html>"))

    with pytest.raises(FelicityApiError, match="non-JSON"):
        await async_login(session, **CREDENTIALS)


@pytest.mark.asyncio
async def test_client_generation_refusal_is_not_a_credential_error() -> None:
    """1006062 says "update your app" — the password was never the problem."""
    session = FakeSession(
        _error_envelope(
            1006062,
            "Due to an upgrade of the Fsolar server, please update your app",
            "Due to an upgrade of the Fsolar server, please update your app",
        )
    )

    with pytest.raises(FelicityClientUpgradeRequired):
        await async_login(session, **CREDENTIALS)


@pytest.mark.asyncio
async def test_rsa_error_is_an_api_error_with_a_hint(caplog) -> None:
    """10010027 means the cloud could not decrypt — never a wrong password."""
    caplog.set_level(logging.ERROR)
    session = FakeSession(_error_envelope(10010027, "RSA ciphertext error", {}))

    with pytest.raises(FelicityApiError, match="encrypted password"):
        await async_login(session, **CREDENTIALS)

    assert "10010027" in _log_text(caplog)


@pytest.mark.asyncio
async def test_success_without_data_is_a_contract_error() -> None:
    session = FakeSession(FakeResponse({"code": 200, "message": "Success"}))

    with pytest.raises(FelicityApiError, match="no token data"):
        await async_login(session, **CREDENTIALS)


@pytest.mark.asyncio
async def test_success_without_token_is_a_contract_error() -> None:
    session = FakeSession(FakeResponse({"code": 200, "data": {"token": ""}}))

    with pytest.raises(FelicityApiError, match="did not return a token"):
        await async_login(session, **CREDENTIALS)


# -- transport ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_http_401_is_an_auth_error() -> None:
    session = FakeSession(FakeResponse(None, status=401, text="denied"))

    with pytest.raises(FelicityAuthError):
        await async_login(session, **CREDENTIALS)


@pytest.mark.asyncio
async def test_http_500_is_a_connection_error() -> None:
    session = FakeSession(FakeResponse(None, status=500, text="boom"))

    with pytest.raises(FelicityConnectionError):
        await async_login(session, **CREDENTIALS)


@pytest.mark.asyncio
async def test_http_400_is_an_api_error() -> None:
    session = FakeSession(FakeResponse(None, status=400, text="bad request"))

    with pytest.raises(FelicityApiError):
        await async_login(session, **CREDENTIALS)
