"""Karar kayıtları: her ret sonradan okunabilir olmalı."""

from tests.conftest import MANIFEST, PUBLISHER, RUNTIME, SECURITY


def _invalid_body() -> dict:
    """Eksik `name`: FastAPI şema reddi (en sık ret yolu)."""
    return {"tenant": "denizbank", "owner_team": "hasar-operasyon", "purpose": "kısa"}


def _conflicting_agent() -> dict:
    return {
        "name": "claim-triage",
        "tenant": "denizbank",
        "owner_team": "hasar-operasyon",
        "purpose": "Hasar ihbarını branşa yönlendirir",
    }


def test_refusal_returns_a_retrievable_decision(client):
    response = client.post("/v1/agents", json=_invalid_body(), headers=PUBLISHER)
    assert response.status_code == 422, response.text
    body = response.json()
    decision_id = body.get("decision_id")
    assert decision_id and decision_id.startswith("dec_"), body

    detail = client.get(f"/v1/decisions/{decision_id}", headers=PUBLISHER)
    assert detail.status_code == 200
    row = detail.json()
    assert row["code"] == body["error"] == "invalid_request"
    assert row["status"] == response.status_code
    assert row["actor"] == "ci-bot"
    assert row["tenant"] == "denizbank"
    assert row["path"] == "/v1/agents"
    assert row["request_id"]


def test_unknown_decision_is_404(client):
    response = client.get("/v1/decisions/dec_missing", headers=PUBLISHER)
    assert response.status_code == 404
    assert response.json()["error"] == "decision_not_found"


def test_auth_refusal_is_recorded_too(client):
    response = client.get("/v1/agents", headers={"Authorization": "Bearer nope"})
    assert response.status_code == 401
    decision_id = response.json().get("decision_id")
    assert decision_id

    row = client.get(f"/v1/decisions/{decision_id}", headers=SECURITY).json()
    assert row["actor"] == "anonymous"
    assert row["code"] == "unauthorized"


def test_foreign_tenant_cannot_read_a_decision(client):
    from agent_registry import store

    store.insert_decision(
        decision_id="dec_globex_1",
        actor="someone",
        tenant="globex",
        method="POST",
        path="/v1/agents",
        status=403,
        code="forbidden_tenant",
        message="no access to tenant globex",
    )
    denied = client.get("/v1/decisions/dec_globex_1", headers=PUBLISHER)
    assert denied.status_code == 403
    allowed = client.get("/v1/decisions/dec_globex_1", headers=SECURITY)
    assert allowed.status_code == 200


def test_recent_decisions_are_listed_newest_first(client):
    for _ in range(2):
        client.post("/v1/agents", json=_invalid_body(), headers=PUBLISHER)

    listing = client.get("/v1/decisions?limit=5", headers=PUBLISHER)
    assert listing.status_code == 200
    rows = listing.json()["decisions"]
    assert len(rows) >= 2
    assert rows[0]["ts"] >= rows[-1]["ts"]
