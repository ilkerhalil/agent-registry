"""Harcama: koşu kayıtlarındaki maliyet tek kaynak; rapor ondan türetilir."""

from __future__ import annotations

from .conftest import EVAL, MANIFEST, RUNTIME, SECURITY

BASE = "/v1/agents/denizbank/claim-triage"


def _promoted(client):
    client.post(
        "/v1/agents",
        json={
            "name": "claim-triage",
            "tenant": "denizbank",
            "owner_team": "hasar-operasyon",
            "purpose": "Hasar ihbarını branşa ve uzmanlığa yönlendirir",
        },
    )
    created = client.post(f"{BASE}/versions", json={"manifest": dict(MANIFEST)}).json()
    client.post(f"{BASE}/versions/2.3.1:validate", json=EVAL)
    assert client.post(f"{BASE}/versions/2.3.1:promote", json={"env": "prod"}).status_code == 200
    return created["manifest_hash"]


def _attest(client, manifest_hash, run_id, cost, outcome="ok"):
    response = client.post(
        f"{BASE}/attest",
        headers=RUNTIME,
        json={
            "version": "2.3.1",
            "env": "prod",
            "manifest_hash": manifest_hash,
            "run_id": run_id,
            "outcome": outcome,
            "cost_usd": cost,
        },
    )
    assert response.status_code == 200, response.text


def test_spend_sums_attested_cost_per_agent_and_model(client):
    manifest_hash = _promoted(client)
    _attest(client, manifest_hash, "run-a", 0.002)
    _attest(client, manifest_hash, "run-b", 0.004)

    report = client.get("/v1/spend?tenant=denizbank", headers=SECURITY)

    assert report.status_code == 200, report.text
    body = report.json()
    assert body["runs"] == 2
    assert body["total_usd"] == 0.006
    assert body["unpriced_runs"] == 0
    assert body["by_agent"][0]["agent"] == "claim-triage"
    assert body["by_model"][0]["model"] == "small-classifier"
    assert body["by_model"][0]["cost_usd"] == 0.006


def test_spend_counts_runs_without_a_price(client):
    manifest_hash = _promoted(client)
    _attest(client, manifest_hash, "run-priced", 0.001)
    _attest(client, manifest_hash, "run-unpriced", None)

    body = client.get("/v1/spend?tenant=denizbank", headers=SECURITY).json()

    assert body["runs"] == 2
    assert body["unpriced_runs"] == 1
    assert body["by_model"][0]["unpriced"] == 1
    assert body["total_usd"] == 0.001


def test_spend_is_tenant_scoped(client):
    manifest_hash = _promoted(client)
    _attest(client, manifest_hash, "run-d1", 0.003)

    body = client.get("/v1/spend?tenant=globex", headers=SECURITY).json()

    assert body["runs"] == 0
    assert body["total_usd"] == 0
    assert body["by_agent"] == []


def test_a_foreign_tenant_key_cannot_read_the_report(client):
    manifest_hash = _promoted(client)
    _attest(client, manifest_hash, "run-x", 0.001)

    denied = client.get("/v1/spend?tenant=globex", headers=RUNTIME)

    assert denied.status_code == 403


def test_spend_rejects_a_window_without_a_timezone(client):
    response = client.get("/v1/spend?tenant=denizbank&since=2026-12-01T00:00:00", headers=SECURITY)

    assert response.status_code == 422
    assert response.json()["error"] == "invalid_window"


def test_spend_window_filters_rows(client):
    manifest_hash = _promoted(client)
    _attest(client, manifest_hash, "run-old", 0.001)

    body = client.get(
        "/v1/spend?tenant=denizbank&since=2999-01-01T00:00:00Z", headers=SECURITY
    ).json()

    assert body["runs"] == 0
