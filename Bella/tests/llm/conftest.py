"""Shared fixtures for the streaming chat layer tests."""
import pytest

from mock_endpoint import MockEndpoint, CHAT_REQUESTS


@pytest.fixture()
def mock_chat(monkeypatch):
    """A running mock endpoint wired into the endpoint configuration.

    The config module reads environment variables at call time, so
    monkeypatched values take effect for everything under test.
    """
    CHAT_REQUESTS.clear()
    server = MockEndpoint().start()
    monkeypatch.setenv("BELLA_BASE_URL", server.base_url)
    monkeypatch.setenv("BELLA_CHAT_MODEL", "mock-chat")
    yield server
    server.stop()
