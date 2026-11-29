"""Audit cursor sayfalama ve zaman filtreleri."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta


def _register(client, name):
    return client.post(
        "/v1/agents",
        json={
            "name": name,
            "tenant": "denizbank",
            "owner_team": "hasar-operasyon",
            "purpose": "Hasar ihbarını branşa ve uzmanlığa yönlendirir",
        },
    )


def _seed(client):
    _register(client, "alpha-agent")
    _register(client, "beta-agent")
    _register(client, "gamma-agent")


def test_audit_pages_backwards_with_a_cursor(client, security_client):
    _seed(client)

    first = security_client.get("/v1/audit", params={"limit": 2}).json()
    second = security_client.get(
        "/v1/audit", params={"limit": 2, "before_id": first["next_before_id"]}
    ).json()

    first_ids = [event["id"] for event in first["events"]]
    second_ids = [event["id"] for event in second["events"]]
    assert len(first_ids) == 2
    assert first["next_before_id"] == first_ids[-1]
    assert set(first_ids).isdisjoint(second_ids)


def test_audit_time_filters(client, security_client):
    _seed(client)
    now = datetime.now(UTC)

    everything = security_client.get("/v1/audit", params={"limit": 50}).json()
    future = security_client.get(
        "/v1/audit", params={"since": (now + timedelta(minutes=5)).isoformat()}
    ).json()
    past = security_client.get(
        "/v1/audit", params={"until": (now - timedelta(minutes=5)).isoformat()}
    ).json()

    assert everything["events"]
    assert future["events"] == []
    assert past["events"] == []


def test_audit_rejects_naive_timestamps(security_client):
    r = security_client.get("/v1/audit", params={"since": "2026-11-01T00:00:00"})

    assert r.status_code == 422
    assert r.json()["error"] == "invalid_timestamp"
