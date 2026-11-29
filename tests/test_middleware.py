"""İstek sertleştirme: gövde boyutu ve hız sınırı."""

from __future__ import annotations

import pytest

from agent_registry.config import get_settings
from agent_registry.middleware import reset_rate_limit


@pytest.fixture(autouse=True)
def _reset_limits():
    reset_rate_limit()
    get_settings.cache_clear()
    yield
    reset_rate_limit()
    get_settings.cache_clear()


def test_oversized_body_is_rejected(anon_client, monkeypatch):
    monkeypatch.setenv("MAX_BODY_BYTES", "128")
    get_settings.cache_clear()

    r = anon_client.post(
        "/v1/agents",
        content=b'{"name":"' + b"a" * 256 + b'"}',
        headers={"Content-Type": "application/json"},
    )

    assert r.status_code == 413
    assert r.json()["error"] == "payload_too_large"
    get_settings.cache_clear()


def test_rate_limit_returns_429_after_the_window_budget(anon_client, monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "2")
    get_settings.cache_clear()

    statuses = [
        anon_client.get("/v1/agents").status_code,
        anon_client.get("/v1/agents").status_code,
        anon_client.get("/v1/agents").status_code,
    ]

    assert statuses[:2] == [401, 401]
    assert statuses[2] == 429
    get_settings.cache_clear()


def test_health_and_ready_are_exempt_from_rate_limiting(anon_client, monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "1")
    get_settings.cache_clear()

    for _ in range(3):
        assert anon_client.get("/healthz").status_code == 200
        assert anon_client.get("/readyz").status_code == 200
    get_settings.cache_clear()
