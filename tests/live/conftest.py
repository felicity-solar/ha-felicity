"""Live integration test fixtures.

These tests hit the real Felicity Cloud API.  They are skipped automatically
when the required environment variables are not set.  Copy .env.example to
.env and fill in your credentials, then run:

    pytest tests/live/ -v

Never commit .env or any real tokens.
"""

from __future__ import annotations

import os

import pytest


def _env(key: str) -> str | None:
    return os.environ.get(key) or None


@pytest.fixture(scope="session")
def live_single_token() -> str:
    token = _env("FELICITY_TOKEN_SINGLE")
    if not token:
        pytest.skip("FELICITY_TOKEN_SINGLE not set — skipping live test")
    return token


@pytest.fixture(scope="session")
def live_single_device_sn() -> str | None:
    return _env("FELICITY_DEVICE_SN_SINGLE")


@pytest.fixture(scope="session")
def live_single_plant_id() -> str | None:
    return _env("FELICITY_PLANT_ID_SINGLE")


@pytest.fixture(scope="session")
def live_master_token() -> str:
    token = _env("FELICITY_TOKEN_MASTER")
    if not token:
        pytest.skip("FELICITY_TOKEN_MASTER not set — skipping live test")
    return token


@pytest.fixture(scope="session")
def live_master_device_sn() -> str | None:
    return _env("FELICITY_DEVICE_SN_MASTER")


@pytest.fixture(scope="session")
def live_master_plant_id() -> str | None:
    return _env("FELICITY_PLANT_ID_MASTER")


@pytest.fixture(scope="session")
def live_api_base_url() -> str:
    return _env("FELICITY_API_BASE_URL") or "https://shine-api.felicitysolar.com"
