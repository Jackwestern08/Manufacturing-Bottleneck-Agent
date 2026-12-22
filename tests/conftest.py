"""Safety rules that pytest applies to every test automatically.

Tests must never spend money: any real API key is hidden from them, and any
attempt to open a network connection fails.
"""

import socket

import pytest


@pytest.fixture(autouse=True)
def no_keys_and_no_internet(monkeypatch):
    for name in ["BOTTLENECK_ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"]:
        monkeypatch.delenv(name, raising=False)

    def refuse(*args, **kwargs):
        raise RuntimeError("A test tried to use the network.")

    monkeypatch.setattr(socket.socket, "connect", refuse)
