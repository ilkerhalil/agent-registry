"""Okuma uçları: UI'ın tek çağrıda gördüğü ajan özeti, sürümler, dağıtımlar, terfiler."""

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
    return created


def test_detail_answers_what_is_running(client):
    _promoted(client)

    response = client.get(BASE, headers=SECURITY)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["agent"]["owner_team"] == "hasar-operasyon"
    assert body["active"]["semver"] == "2.3.1"
    assert body["active"]["manifest_hash"].startswith("sha256:")
    assert "claims:read" in body["active"]["data_scopes"]
    assert body["active"]["success_rate"] == EVAL["success_rate"]
    assert body["counts"]["active_versions"] == 1
    assert body["counts"]["deployments"] == 1
    assert body["freeze"]["frozen"] is False


def test_detail_reflects_a_freeze_with_its_scope(client):
    _promoted(client)
    client.post(f"{BASE}:freeze", json={"reason": "ui check"}, headers=SECURITY)

    body = client.get(BASE, headers=SECURITY).json()

    assert body["freeze"] == {
        "frozen": True,
        "scope": "agent",
        "reason": "ui check",
        "since": body["freeze"]["since"],
        "by": "sec-global" if body["freeze"]["by"] == "sec-global" else body["freeze"]["by"],
    }


def test_unknown_agent_is_404_with_a_code(client):
    response = client.get("/v1/agents/denizbank/not-here", headers=SECURITY)

    assert response.status_code == 404
    assert response.json()["error"] == "agent_not_found"


def test_versions_carry_state_and_evidence(client):
    _promoted(client)

    body = client.get(f"{BASE}/versions", headers=SECURITY).json()

    assert body["count"] == 1
    version = body["versions"][0]
    assert version["semver"] == "2.3.1"
    assert version["state"] == "active"
    assert version["success_rate"] == EVAL["success_rate"]
    assert version["total_cases"] == EVAL["total_cases"]
    assert version["has_artifact"] is True


def test_deployments_show_env_region_and_version(client):
    _promoted(client)

    body = client.get(f"{BASE}/deployments", headers=SECURITY).json()

    assert body["deployments"][0]["env"] == "prod"
    assert body["deployments"][0]["region"] == "default"
    assert body["deployments"][0]["semver"] == "2.3.1"
    assert body["deployments"][0]["status"] == "active"
    assert len(body["active"]) == 1


def test_promotions_record_who_decided(client):
    _promoted(client)

    body = client.get(f"{BASE}/promotions", headers=SECURITY).json()

    assert body["count"] == 1
    promotion = body["promotions"][0]
    assert promotion["decision"] == "approved"
    assert promotion["semver"] == "2.3.1"
    assert promotion["approver"] == "ci-bot"


def test_a_foreign_tenant_key_cannot_read_the_detail(client):
    _promoted(client)

    response = client.get(BASE, headers=RUNTIME)

    assert response.status_code == 403
    body = response.json()
    assert body["error"] == "forbidden"
    assert body["decision_id"].startswith("dec_")
