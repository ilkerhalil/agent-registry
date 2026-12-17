"""Liste uçları kiracı sınırını wildcard olmayan anahtarlarda da korur.

`/v1/decisions`, `/v1/frozen`, `/v1/audit`: `tenant` verilmezse "hepsi" anlamına gelmemeli.
Tek kiracılı anahtar kendi kiracısına süzülür; birden çok kiracısı olan ama `*` taşımayan
anahtar tenant söylemeden listeleyemez (400 `tenant_required`); yalnız `*` tümünü görür.
"""

from __future__ import annotations

import pytest

from agent_registry import store
from agent_registry.config import ApiKey, get_settings

from .conftest import SECURITY

MULTI = "multi-acme-denizbank"
SINGLE = "sec-acme"


@pytest.fixture
def scoped(monkeypatch):
    settings = get_settings()
    keys = dict(settings.api_keys)
    keys[MULTI] = ApiKey(
        actor="multi",
        roles=["publisher", "security", "runtime"],
        tenants=["acme", "denizbank"],
    )
    keys[SINGLE] = ApiKey(actor="sec-acme", roles=["security"], tenants=["acme"])
    monkeypatch.setattr(settings, "api_keys", keys, raising=False)
    return {
        "multi": {"Authorization": f"Bearer {MULTI}"},
        "single": {"Authorization": f"Bearer {SINGLE}"},
    }


def _two_tenants_of_noise() -> None:
    for decision_id, tenant in (("d-acme", "acme"), ("d-den", "denizbank")):
        store.insert_decision(
            decision_id=decision_id,
            actor="x",
            tenant=tenant,
            method="GET",
            path=f"/v1/agents/{tenant}/x",
            status=404,
            code="unknown_agent",
            message="m",
        )
    store.record_revocation(tenant="acme", name="a1", frozen=True, reason="r", actor="x")
    store.record_revocation(tenant="denizbank", name="d1", frozen=True, reason="r", actor="x")
    for object_id, tenant in (("acme/a1", "acme"), ("denizbank/d1", "denizbank")):
        store.insert_audit(
            actor="x",
            action="agent.freeze",
            object_type="agent",
            object_id=object_id,
            detail={"tenant": tenant},
        )


def test_a_multi_tenant_key_must_name_the_tenant_for_decisions(client, scoped):
    _two_tenants_of_noise()

    refused = client.get("/v1/decisions", headers=scoped["multi"])
    scoped_rows = client.get("/v1/decisions?tenant=acme", headers=scoped["multi"])

    assert refused.status_code == 400
    assert refused.json()["error"] == "tenant_required"
    assert {row["tenant"] for row in scoped_rows.json()["decisions"]} == {"acme"}


def test_a_single_tenant_key_sees_only_its_own_decisions(client, scoped):
    _two_tenants_of_noise()

    rows = client.get("/v1/decisions", headers=scoped["single"]).json()["decisions"]

    assert rows and {row["tenant"] for row in rows} == {"acme"}


def test_a_wildcard_key_still_sees_both_decisions(client, scoped):
    _two_tenants_of_noise()

    rows = client.get("/v1/decisions", headers=SECURITY).json()["decisions"]

    assert {"acme", "denizbank"} <= {row["tenant"] for row in rows}


def test_a_multi_tenant_key_must_name_the_tenant_for_frozen(client, scoped):
    _two_tenants_of_noise()

    refused = client.get("/v1/frozen", headers=scoped["multi"])
    scoped_rows = client.get("/v1/frozen?tenant=acme", headers=scoped["multi"])

    assert refused.status_code == 400
    assert refused.json()["error"] == "tenant_required"
    assert {row["tenant"] for row in scoped_rows.json()["frozen"]} == {"acme"}


def test_a_single_tenant_key_sees_only_its_own_freezes(client, scoped):
    _two_tenants_of_noise()

    rows = client.get("/v1/frozen", headers=scoped["single"]).json()["frozen"]

    assert rows and {row["tenant"] for row in rows} == {"acme"}


def test_the_audit_list_honours_the_key_tenant_too(client, scoped):
    _two_tenants_of_noise()

    refused = client.get("/v1/audit", headers=scoped["multi"])
    single = client.get("/v1/audit", headers=scoped["single"]).json()["events"]
    everything = client.get("/v1/audit", headers=SECURITY).json()["events"]

    assert refused.status_code == 400
    assert single and all(event["object_id"].startswith("acme/") for event in single)
    assert {"acme/a1", "denizbank/d1"} <= {event["object_id"] for event in everything}
