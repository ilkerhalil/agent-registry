"""Katalog okuma ve etki analizinde rol/tenant denetimi."""

from __future__ import annotations

from .conftest import EVAL, MANIFEST

BASE = "/v1/agents/denizbank/claim-triage"


def _seed_and_promote(client):
    client.put(
        "/v1/catalogs/teams/hasar-operasyon",
        json={
            "on_call": "hasar-nobet",
            "allowed_scopes": ["claims:read", "branches:read", "branches:write"],
        },
    )
    for tool, owner in (
        ("policy_lookup", "platform"),
        ("claim_read", "hasar-operasyon"),
        ("branch_assign", "hasar-operasyon"),
    ):
        client.put(f"/v1/catalogs/tools/{tool}", json={"owner": owner})
    client.put(
        "/v1/catalogs/models/small-classifier",
        json={"provider": "internal", "version": "1.4.0", "released_at": "2026-06-01"},
    )
    client.put(
        "/v1/catalogs/models/large-reasoner",
        json={"provider": "cloud", "version": "2026-11", "released_at": "2026-11-10"},
    )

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
    client.post(f"{BASE}/versions/2.3.1:validate", json=EVAL)
    client.post(f"{BASE}/versions/2.3.1:promote", json={"env": "prod"})


def test_runtime_role_cannot_read_catalogues(runtime_client):
    for path in ("/v1/catalogs/tools", "/v1/catalogs/models", "/v1/catalogs/teams"):
        assert runtime_client.get(path).status_code == 403


def test_impact_is_tenant_scoped(client, security_client):
    _seed_and_promote(client)

    denizbank = client.get("/v1/catalogs/tools/policy_lookup/impact").json()
    other = security_client.get("/v1/catalogs/tools/policy_lookup/impact?tenant=other").json()

    assert len(denizbank["agents"]) == 1
    assert denizbank["tenant"] == "denizbank"
    assert other["agents"] == []
