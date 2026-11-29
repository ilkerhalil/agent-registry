"""Readiness ucu."""

from __future__ import annotations

from agent_registry.api import routes_core


def test_readyz_reports_ok_when_the_database_answers(anon_client):
    r = anon_client.get("/readyz")

    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_readyz_reports_unavailable_when_the_database_fails(anon_client, monkeypatch):
    def broken():
        raise RuntimeError("database down")

    monkeypatch.setattr(routes_core, "ping", broken)

    r = anon_client.get("/readyz")

    assert r.status_code == 503
    assert r.json() == {"status": "unavailable"}
