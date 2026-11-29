"""Uyum dışa aktarımı: JSONL audit."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta


def _register(client):
    return client.post(
        "/v1/agents",
        json={
            "name": "claim-triage",
            "tenant": "denizbank",
            "owner_team": "hasar-operasyon",
            "purpose": "Hasar ihbarını branşa ve uzmanlığa yönlendirir",
        },
    )


def test_export_returns_jsonl_for_the_tenant(client, security_client):
    _register(client)

    r = security_client.get("/v1/export/audit?tenant=denizbank")

    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/x-ndjson")
    rows = [json.loads(line) for line in r.text.splitlines()]
    assert rows[0]["action"] == "agent.register"
    assert rows[0]["object_id"] == "denizbank/claim-triage"


def test_export_is_tenant_scoped(client, security_client):
    _register(client)

    r = security_client.get("/v1/export/audit?tenant=other")

    assert r.status_code == 200
    assert r.text == ""


def test_export_respects_time_filters(client, security_client):
    _register(client)
    future = (datetime.now(UTC) + timedelta(minutes=5)).isoformat()

    r = security_client.get("/v1/export/audit", params={"since": future})

    assert r.status_code == 200
    assert r.text == ""


def test_export_requires_security_role(client):
    r = client.get("/v1/export/audit")

    assert r.status_code == 403
