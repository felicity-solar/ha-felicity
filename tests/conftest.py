"""Shared fixtures for the Felicity Energy tests."""

from __future__ import annotations

import sys

import pytest

if sys.platform == "win32":  # pragma: no cover - local development only
    # The Home Assistant test plugin disables sockets for every test. On
    # Windows, asyncio's ProactorEventLoop creates a socketpair for its self
    # pipe, so a globally disabled socket module breaks the event loop before
    # a single test can run. Linux CI keeps the protection enabled.
    import pytest_socket

    pytest_socket.disable_socket = lambda *args, **kwargs: None


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Load custom_components in every test."""
    yield
