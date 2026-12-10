"""Acil durdurma: dondurulmuş ajan çözümlenmez, koşan ajan imleçten görür."""

from agent_registry import store

from .conftest import EVAL, MANIFEST, PUBLISHER, SECURITY
from .test_catalogs import _seed_catalogs

BASE = "/v1/agents/denizbank/claim-triage"


def _promoted(client):
    _seed_catalogs(client)
    client.post(
        "/v1/agents",
        json={
            "name": "claim-triage",
            "tenant": "denizbank",
            "owner_team": "hasar-operasyon",
            "purpose": "Hasar ihbarını branşa ve uzmanlığa yönlendirir",
        },
    )
    client.post(f"{BASE}/versions", json={"manifest": dict(MANIFEST)})
    assert client.post(f"{BASE}/versions/2.3.1:validate", json=EVAL).status_code == 200
    assert client.post(f"{BASE}/versions/2.3.1:promote", json={"env": "prod"}).status_code == 200


def test_freeze_makes_resolve_refuse_with_the_reason(client):
    _promoted(client)
    assert client.get(f"{BASE}/resolve").status_code == 200

    frozen = client.post(
        f"{BASE}:freeze", json={"reason": "prompt injection in the wild"}, headers=SECURITY
    )
    assert frozen.status_code == 200, frozen.text
    assert frozen.json()["frozen"] is True

    refused = client.get(f"{BASE}/resolve")
    assert refused.status_code == 423
    body = refused.json()
    assert body["error"] == "agent_frozen"
    assert body["detail"]["reason"] == "prompt injection in the wild"
    assert body["detail"]["frozen_by"] == "security-bot"
    assert body["decision_id"].startswith("dec_")


def test_unfreeze_restores_resolve(client):
    _promoted(client)
    client.post(f"{BASE}:freeze", json={"reason": "drill"}, headers=SECURITY)
    assert client.post(f"{BASE}:unfreeze", headers=SECURITY).status_code == 200
    assert client.get(f"{BASE}/resolve").status_code == 200


def test_double_freeze_and_double_unfreeze_are_refused(client):
    _promoted(client)
    assert (
        client.post(f"{BASE}:freeze", json={"reason": "first"}, headers=SECURITY).status_code == 200
    )
    again = client.post(f"{BASE}:freeze", json={"reason": "second"}, headers=SECURITY)
    assert again.status_code == 409
    assert again.json()["error"] == "already_frozen"

    assert client.post(f"{BASE}:unfreeze", headers=SECURITY).status_code == 200
    twice = client.post(f"{BASE}:unfreeze", headers=SECURITY)
    assert twice.status_code == 409
    assert twice.json()["error"] == "not_frozen"


def test_freezing_an_unknown_agent_is_404(client):
    response = client.post(
        "/v1/agents/denizbank/ghost:freeze", json={"reason": "no such agent"}, headers=SECURITY
    )
    assert response.status_code == 404
    assert response.json()["error"] == "agent_not_found"


def test_only_security_role_can_freeze(client):
    _promoted(client)
    denied = client.post(f"{BASE}:freeze", json={"reason": "not my call"}, headers=PUBLISHER)
    assert denied.status_code == 403
    assert client.get(f"{BASE}/resolve").status_code == 200


def test_freeze_is_written_to_the_audit_trail(client):
    _promoted(client)
    client.post(f"{BASE}:freeze", json={"reason": "audit check"}, headers=SECURITY)

    events = store.audit_events(object_type="agent", object_id="denizbank/claim-triage")
    freeze_events = [e for e in events if e["action"] == "agent.freeze"]
    assert freeze_events
    assert freeze_events[0]["detail"]["reason"] == "audit check"


def test_revocations_cursor_moves_and_reports_deltas(client):
    _promoted(client)
    client.post(f"{BASE}:freeze", json={"reason": "cursor"}, headers=SECURITY)
    client.post(f"{BASE}:unfreeze", headers=SECURITY)

    everything = client.get("/v1/revocations?since=0").json()
    assert len(everything["changes"]) == 2
    assert [c["frozen"] for c in everything["changes"]] == [True, False]
    cursor = everything["cursor"]
    assert cursor == everything["changes"][-1]["id"]

    nothing_new = client.get(f"/v1/revocations?since={cursor}", headers=SECURITY).json()
    assert nothing_new["changes"] == []
    assert nothing_new["cursor"] == cursor


def test_frozen_list_shows_state_and_clears_after_unfreeze(client):
    _promoted(client)
    client.post(f"{BASE}:freeze", json={"reason": "listing"}, headers=SECURITY)
    listed = client.get("/v1/frozen").json()
    assert listed["count"] == 1
    assert listed["frozen"][0]["name"] == "claim-triage"

    client.post(f"{BASE}:unfreeze", headers=SECURITY)
    assert client.get("/v1/frozen").json()["count"] == 0


def test_a_tenant_freeze_stops_every_agent_in_it(client):
    _promoted(client)
    assert client.get(f"{BASE}/resolve").status_code == 200

    frozen = client.post(
        "/v1/tenants/denizbank:freeze",
        json={"reason": "credential leak, stop everything"},
        headers=SECURITY,
    )
    assert frozen.status_code == 200, frozen.text
    assert frozen.json()["scope"] == "tenant"

    refused = client.get(f"{BASE}/resolve")
    assert refused.status_code == 423
    body = refused.json()
    assert body["error"] == "tenant_frozen"
    assert body["detail"]["scope"] == "tenant"
    assert body["detail"]["reason"] == "credential leak, stop everything"


def test_unfreezing_the_tenant_does_not_touch_an_agent_freeze(client):
    """Kapsam ayrımı: kiracı açılırken tek ajan dondurulmuş kalabilir."""
    _promoted(client)
    client.post(f"{BASE}:freeze", json={"reason": "agent-level"}, headers=SECURITY)
    client.post("/v1/tenants/denizbank:freeze", json={"reason": "tenant-level"}, headers=SECURITY)

    assert client.post("/v1/tenants/denizbank:unfreeze", headers=SECURITY).status_code == 200
    still_frozen = client.get(f"{BASE}/resolve")

    assert still_frozen.status_code == 423
    assert still_frozen.json()["error"] == "agent_frozen"


def test_tenant_freeze_appears_in_the_frozen_list_with_its_scope(client):
    _promoted(client)
    client.post("/v1/tenants/denizbank:freeze", json={"reason": "listing"}, headers=SECURITY)

    rows = client.get("/v1/frozen?tenant=denizbank", headers=SECURITY).json()["frozen"]

    assert [(row["name"], row["scope"]) for row in rows] == [("*", "tenant")]


def test_double_tenant_freeze_is_refused(client):
    _promoted(client)
    assert (
        client.post(
            "/v1/tenants/denizbank:freeze", json={"reason": "first"}, headers=SECURITY
        ).status_code
        == 200
    )
    again = client.post("/v1/tenants/denizbank:freeze", json={"reason": "second"}, headers=SECURITY)

    assert again.status_code == 409
    assert again.json()["error"] == "already_frozen"
