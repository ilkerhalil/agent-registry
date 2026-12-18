"""Acil durdurma: dondurulmuş ajan çözümlenmez, koşan ajan imleçten görür."""

import json

import pytest
from fastapi.testclient import TestClient

from agent_registry import store
from agent_registry.api import app
from agent_registry.config import get_settings

from .conftest import API_KEYS, EVAL, MANIFEST, RUNTIME, SECURITY
from .test_catalogs import _seed_catalogs

BASE = "/v1/agents/denizbank/claim-triage"


def _unfreeze(client, base: str = BASE, security: dict | None = None):
    """Sahip ekip ister, güvenlik onaylar — tek aktör çözemez."""
    asked = client.post(f"{base}:request-unfreeze")
    assert asked.status_code == 200, asked.text
    return client.post(
        f"{base}:unfreeze",
        params={"request_id": asked.json()["request_id"]},
        headers=security or SECURITY,
    )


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
    assert _unfreeze(client).status_code == 200
    assert client.get(f"{BASE}/resolve").status_code == 200


def test_double_freeze_and_double_unfreeze_are_refused(client):
    _promoted(client)
    assert (
        client.post(f"{BASE}:freeze", json={"reason": "first"}, headers=SECURITY).status_code == 200
    )
    again = client.post(f"{BASE}:freeze", json={"reason": "second"}, headers=SECURITY)
    assert again.status_code == 409
    assert again.json()["error"] == "already_frozen"

    asked = client.post(f"{BASE}:request-unfreeze")
    rid = asked.json()["request_id"]
    assert (
        client.post(f"{BASE}:unfreeze", params={"request_id": rid}, headers=SECURITY).status_code
        == 200
    )
    twice = client.post(f"{BASE}:unfreeze", params={"request_id": rid}, headers=SECURITY)
    assert twice.status_code == 409
    assert twice.json()["error"] == "not_frozen"


def test_freezing_an_unknown_agent_is_404(client):
    response = client.post(
        "/v1/agents/denizbank/ghost:freeze", json={"reason": "no such agent"}, headers=SECURITY
    )
    assert response.status_code == 404
    assert response.json()["error"] == "agent_not_found"


def test_only_security_or_the_owner_team_can_freeze(client):
    _promoted(client)
    denied = client.post(f"{BASE}:freeze", json={"reason": "not my call"}, headers=RUNTIME)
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
    _unfreeze(client)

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

    _unfreeze(client)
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


def test_the_owner_team_can_freeze_its_own_agent(client):
    _promoted(client)

    frozen = client.post(f"{BASE}:freeze", json={"reason": "takılan çağrı yığını"})

    assert frozen.status_code == 200, frozen.text
    assert client.get(f"{BASE}/resolve").status_code == 423


def test_a_single_actor_cannot_unfreeze(client):
    _promoted(client)
    client.post(f"{BASE}:freeze", json={"reason": "drill"}, headers=SECURITY)

    refused = client.post(f"{BASE}:unfreeze", headers=SECURITY)

    assert refused.status_code == 409
    assert refused.json()["error"] == "second_approver_required"
    assert client.get(f"{BASE}/resolve").status_code == 423


def test_the_requester_cannot_approve_their_own_unfreeze_request(client):
    _promoted(client)
    client.post(f"{BASE}:freeze", json={"reason": "drill"}, headers=SECURITY)
    asked = client.post(f"{BASE}:request-unfreeze", headers=SECURITY)
    assert asked.status_code == 200, asked.text

    refused = client.post(
        f"{BASE}:unfreeze",
        params={"request_id": asked.json()["request_id"]},
        headers=SECURITY,
    )

    assert refused.status_code == 409
    assert refused.json()["error"] == "self_approval"


def test_a_publisher_cannot_approve_an_unfreeze(client):
    _promoted(client)
    client.post(f"{BASE}:freeze", json={"reason": "drill"}, headers=SECURITY)
    asked = client.post(f"{BASE}:request-unfreeze")
    assert asked.status_code == 200

    refused = client.post(f"{BASE}:unfreeze", params={"request_id": asked.json()["request_id"]})

    assert refused.status_code == 403


def test_an_expired_unfreeze_request_is_refused(client, monkeypatch):
    _promoted(client)
    client.post(f"{BASE}:freeze", json={"reason": "drill"}, headers=SECURITY)
    monkeypatch.setenv("UNFREEZE_REQUEST_TTL_MINUTES", "0")
    from agent_registry.config import get_settings

    get_settings.cache_clear()
    try:
        asked = client.post(f"{BASE}:request-unfreeze")
        assert asked.status_code == 200
        refused = client.post(
            f"{BASE}:unfreeze",
            params={"request_id": asked.json()["request_id"]},
            headers=SECURITY,
        )
    finally:
        get_settings.cache_clear()

    assert refused.status_code == 409
    assert refused.json()["error"] == "unfreeze_request_expired"


def test_an_unfreeze_request_belongs_to_one_agent(client):
    _promoted(client)
    client.post(f"{BASE}:freeze", json={"reason": "drill"}, headers=SECURITY)
    asked = client.post(f"{BASE}:request-unfreeze")
    assert asked.status_code == 200
    other = client.post(
        "/v1/agents/denizbank/other:unfreeze",
        params={"request_id": asked.json()["request_id"]},
        headers=SECURITY,
    )
    assert other.status_code == 404


@pytest.fixture
def other_tenant_client(monkeypatch):
    keys = {
        **API_KEYS,
        "pub-acme": {"actor": "acme-bot", "roles": ["publisher"], "tenants": ["acme"]},
    }
    monkeypatch.setenv("REGISTRY_API_KEYS", json.dumps(keys))
    get_settings.cache_clear()
    yield TestClient(app, headers={"Authorization": "Bearer pub-acme"})
    get_settings.cache_clear()


def test_a_publisher_from_another_tenant_cannot_freeze(client, other_tenant_client):
    _promoted(client)

    denied = other_tenant_client.post(f"{BASE}:freeze", json={"reason": "not my tenant"})

    assert denied.status_code == 403
    assert denied.json()["error"] == "forbidden_tenant"
    assert client.get(f"{BASE}/resolve").status_code == 200
