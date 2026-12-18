"""Dört göz onayı: pending terfi farklı aktörlerle tamamlanır."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from agent_registry import cli
from agent_registry.api import app
from agent_registry.config import get_settings
from agent_registry.db import pool

from .conftest import API_KEYS, EVAL, MANIFEST

BASE = "/v1/agents/denizbank/claim-triage"
SECOND = {"Authorization": "Bearer pub-denizbank-2"}


@pytest.fixture
def two_approvals(monkeypatch):
    keys = {
        **API_KEYS,
        "pub-denizbank-2": {
            "actor": "second-approver",
            "roles": ["publisher"],
            "tenants": ["denizbank"],
        },
    }
    monkeypatch.setenv("REGISTRY_API_KEYS", json.dumps(keys))
    monkeypatch.setenv("PROMOTION_REQUIRED_APPROVALS", "2")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def second_client(two_approvals):
    return TestClient(app, headers=SECOND)


def _validated(client):
    client.post(
        "/v1/agents",
        json={
            "name": "claim-triage",
            "tenant": "denizbank",
            "owner_team": "hasar-operasyon",
            "purpose": "Hasar ihbarını branşa ve uzmanlığa yönlendirir",
        },
    )
    client.post(f"{BASE}/versions", json={"manifest": MANIFEST})
    assert client.post(f"{BASE}/versions/2.3.1:validate", json=EVAL).status_code == 200


def _request(client) -> int:
    r = client.post(f"{BASE}/versions/2.3.1:promote", json={"env": "prod"})
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "pending"
    return r.json()["promotion_id"]


def test_promotion_is_pending_until_a_second_actor_approves(two_approvals, client, second_client):
    _validated(client)
    promotion_id = _request(client)

    assert client.get(f"{BASE}/resolve").status_code == 404

    approval = second_client.post(f"/v1/promotions/{promotion_id}/approve")

    assert approval.status_code == 200, approval.text
    assert approval.json()["state"] == "active"
    assert client.get(f"{BASE}/resolve").json()["version"] == "2.3.1"


def test_requester_cannot_approve_their_own_promotion(two_approvals, client):
    _validated(client)
    promotion_id = _request(client)

    r = client.post(f"/v1/promotions/{promotion_id}/approve")

    assert r.status_code == 409
    assert r.json()["error"] == "self_approval"


def test_same_actor_cannot_approve_twice(two_approvals, client, second_client):
    _validated(client)
    promotion_id = _request(client)
    assert second_client.post(f"/v1/promotions/{promotion_id}/approve").status_code == 200

    r = second_client.post(f"/v1/promotions/{promotion_id}/approve")

    assert r.status_code == 409
    assert r.json()["error"] == "promotion_not_pending"


def _expire(promotion_id: int) -> None:
    with pool().connection() as conn:
        conn.execute(
            "UPDATE promotion SET expires_at = now() - interval '1 minute' WHERE id = %s",
            (promotion_id,),
        )
        conn.commit()


def test_expired_request_cannot_be_approved(two_approvals, client, second_client):
    _validated(client)
    promotion_id = _request(client)
    _expire(promotion_id)

    r = second_client.post(f"/v1/promotions/{promotion_id}/approve")

    assert r.status_code == 409
    assert r.json()["error"] == "approval_expired"


def test_expire_approvals_cli_rejects_expired_requests(
    two_approvals, client, second_client, capsys
):
    _validated(client)
    promotion_id = _request(client)
    _expire(promotion_id)

    assert cli.main(["expire-approvals"]) == 0
    assert "expired 1 pending promotion(s)" in capsys.readouterr().out

    r = second_client.post(f"/v1/promotions/{promotion_id}/approve")
    assert r.status_code == 409
    assert r.json()["error"] == "promotion_not_pending"


def test_single_approval_keeps_the_existing_flow(client):
    _validated(client)

    r = client.post(f"{BASE}/versions/2.3.1:promote", json={"env": "prod"})

    assert r.status_code == 200
    assert r.json()["state"] == "active"


def test_approval_is_audited(two_approvals, client, second_client, security_client):
    _validated(client)
    promotion_id = _request(client)
    second_client.post(f"/v1/promotions/{promotion_id}/approve")

    events = security_client.get("/v1/audit?object_id=denizbank/claim-triage@2.3.1").json()
    actions = {e["action"] for e in events["events"]}

    assert {"version.promote_requested", "version.promote_approved"} <= actions


COMPLIANCE = {"Authorization": "Bearer comp-denizbank"}


@pytest.fixture
def compliance_client(monkeypatch):
    keys = {
        **API_KEYS,
        "comp-denizbank": {
            "actor": "compliance-bot",
            "roles": ["compliance"],
            "tenants": ["denizbank"],
        },
    }
    monkeypatch.setenv("REGISTRY_API_KEYS", json.dumps(keys))
    get_settings.cache_clear()
    yield TestClient(app, headers=COMPLIANCE)
    get_settings.cache_clear()


def _skip_content(security_client):
    response = security_client.put(
        "/v1/policies/skip-content", json={"rules": {"approvals_on_content_change": False}}
    )
    assert response.status_code == 200, response.text


def _second_version(client, **changes) -> str:
    version = changes.pop("version", "2.3.2")
    manifest = dict(MANIFEST, version=version, **changes)
    assert client.post(f"{BASE}/versions", json={"manifest": manifest}).status_code == 201
    assert client.post(f"{BASE}/versions/{version}:validate", json=EVAL).status_code == 200
    return version


def test_a_content_only_change_is_pending_by_default(two_approvals, client, second_client):
    _validated(client)
    pid = _request(client)
    assert second_client.post(f"/v1/promotions/{pid}/approve").status_code == 200
    version = _second_version(client, purpose="Yeni amaç cümlesi")

    response = client.post(f"{BASE}/versions/{version}:promote", json={"env": "prod"})

    assert response.status_code == 200
    assert response.json()["state"] == "pending"
    assert response.json()["change_class"] == "content"


def test_a_content_only_change_can_skip_approval_when_the_policy_allows_it(
    two_approvals, client, second_client, security_client
):
    _skip_content(security_client)
    _validated(client)
    pid = _request(client)
    assert second_client.post(f"/v1/promotions/{pid}/approve").status_code == 200
    version = _second_version(client, purpose="Yeni amaç cümlesi")

    response = client.post(f"{BASE}/versions/{version}:promote", json={"env": "prod"})

    assert response.status_code == 200, response.text
    assert response.json()["state"] == "active"
    assert response.json()["change_class"] == "content"
    events = security_client.get("/v1/audit", params={"object_type": "version"}).json()["events"]
    promote = [e for e in events if e["action"] == "version.promote"]
    assert promote
    newest = max(promote, key=lambda e: e["id"])
    assert newest["detail"]["approval_skipped"] == "content_only"


def test_an_authority_change_never_skips_approval(
    two_approvals, client, second_client, security_client
):
    _skip_content(security_client)
    _validated(client)
    pid = _request(client)
    assert second_client.post(f"/v1/promotions/{pid}/approve").status_code == 200
    version = _second_version(client, human_gate="tutar > 10.000 TL ise onay")

    response = client.post(f"{BASE}/versions/{version}:promote", json={"env": "prod"})

    assert response.status_code == 200
    assert response.json()["state"] == "pending"
    assert response.json()["change_class"] == "authority"


def test_a_cloud_change_needs_security_and_compliance(client, security_client, compliance_client):
    rules = {"required_approver_roles": {"cloud_allowed": ["security", "compliance"]}}
    assert security_client.put("/v1/policies/cloud-roles", json={"rules": rules}).status_code == 200
    _validated(client)

    requested = client.post(f"{BASE}/versions/2.3.1:promote", json={"env": "prod"})

    assert requested.status_code == 200, requested.text
    assert requested.json()["state"] == "pending"
    assert requested.json()["required_roles"] == ["compliance", "security"]
    promotion_id = requested.json()["promotion_id"]

    first = compliance_client.post(f"/v1/promotions/{promotion_id}/approve")
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "pending"
    assert first.json()["missing_roles"] == ["security"]

    second = security_client.post(f"/v1/promotions/{promotion_id}/approve")
    assert second.status_code == 200, second.text
    assert second.json()["state"] == "active"


def test_the_first_version_always_needs_approval_even_when_content_is_skippable(
    two_approvals, client, security_client
):
    _skip_content(security_client)
    _validated(client)

    response = client.post(f"{BASE}/versions/2.3.1:promote", json={"env": "prod"})

    assert response.status_code == 200
    assert response.json()["state"] == "pending"
    assert response.json()["change_class"] == "initial"
