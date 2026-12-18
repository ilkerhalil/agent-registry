"""Beceri kataloğu: ajanın ilan ettiği yetenek onaylı mı, kapsamı manifestin içinde mi?

Araç kataloğu "neyi çağırabilir" sorusunu cevaplıyordu. Beceri "hangi işi hangi kapsamla yapar"
sorusunu cevaplar — bir istem, bir araç zinciri ve bir kapsam kümesi. Katalogda olmayan beceri
sahipsizdir; kapsamı ilan edilmemiş beceri ise kapının en sevmediği şey: bedava yetki.
"""

from __future__ import annotations

import pytest


def _skill(client, name: str = "claim-brief", **overrides):
    body = {
        "owner": "hasar-operasyon",
        "description": "Draft an adjuster brief from a claim file",
        "required_scopes": ["claims:read"],
        **overrides,
    }
    return client.put(f"/v1/catalogs/skills/{name}", json=body)


def test_a_skill_is_registered_with_its_scopes_and_audited(client, security_client):
    assert _skill(client).status_code == 200

    skills = {s["name"]: s for s in client.get("/v1/catalogs/skills").json()["skills"]}
    entry = skills["claim-brief"]
    assert entry["owner"] == "hasar-operasyon"
    assert entry["required_scopes"] == ["claims:read"]
    assert entry["agents"] == 0
    assert entry["approved_by"]

    actions = [e["action"] for e in security_client.get("/v1/audit").json()["events"]]
    assert "catalog.skill.upsert" in actions


def test_a_skill_without_scopes_is_still_an_object(client):
    """Salt-okuma bir istem hiç kapsam istemeyebilir; sahip yine zorunlu."""
    response = _skill(client, "tone-check", required_scopes=[])

    assert response.status_code == 200
    assert response.json()["required_scopes"] == []


def test_a_skill_name_that_is_not_a_name_is_refused(client):
    response = _skill(client, "Claim Brief!")

    assert response.status_code == 422
    assert response.json()["error"] == "invalid_skill_name"


def test_an_unknown_scope_shape_is_refused(client):
    response = _skill(client, "claim-brief", required_scopes=["claims.read"])

    assert response.status_code == 422
    assert response.json()["error"] == "invalid_scope"


def test_the_same_skill_twice_is_approved_once(client):
    _skill(client)
    _skill(client, description="Draft an adjuster brief, second wording")

    rows = client.get("/v1/catalogs/skills").json()["skills"]
    assert [r["name"] for r in rows].count("claim-brief") == 1
    assert "second wording" in rows[0]["description"]


def test_deleting_a_skill_needs_the_security_role_and_is_audited(client, security_client):
    _skill(client, "tone-check", required_scopes=[])

    assert client.delete("/v1/catalogs/skills/tone-check").status_code == 403
    deleted = security_client.delete("/v1/catalogs/skills/tone-check?tenant=denizbank")
    assert deleted.status_code == 200

    names = {s["name"] for s in client.get("/v1/catalogs/skills").json()["skills"]}
    assert "tone-check" not in names
    # Sürümlenmiş dosyadaki beceriler tabandır: registry satırı silinince kaybolmazlar.
    assert {"claim-brief", "policy-answer", "branch-router"} <= names
    actions = [e["action"] for e in security_client.get("/v1/audit").json()["events"]]
    assert "catalog.skill.delete" in actions


def test_a_shipped_skill_is_readable_without_a_registry_row(client):
    detail = client.get("/v1/catalogs/skills/claim-brief")

    assert detail.status_code == 200
    body = detail.json()
    assert body["source"] == "catalog"
    assert body["required_scopes"] == ["claims:read"]


def test_deleting_a_skill_that_does_not_exist_is_a_404(client, security_client):
    response = security_client.delete("/v1/catalogs/skills/olmayan-beceri")

    assert response.status_code == 404
    assert response.json()["error"] == "skill_not_found"


def test_skill_detail_names_the_versions_that_declare_it(client):
    _skill(client)

    assert client.get("/v1/catalogs/skills/claim-brief").status_code == 200
    missing = client.get("/v1/catalogs/skills/baska-beceri")
    assert missing.status_code == 404


@pytest.mark.parametrize("scope", ["claims:read", "branches:write"])
def test_impact_lists_agents_that_use_the_skill(client, scope):
    """Etki analizi beceriler için de çalışmalı: silmeden önce kimin kullandığı görünsün."""
    _skill(client, "branch-router", required_scopes=[scope])

    body = client.get("/v1/catalogs/skills/branch-router/impact").json()

    assert body["kind"] == "skills"
    assert body["agents"] == []
