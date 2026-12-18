"""Kimin adına: son kullanıcı denetim kaydında ve attestation satırında; token asla.

`subject_type` (customer/employee/system) + `subject` (takma adlı kimlik) ikilisi ya birlikte
gönderilir ya hiç. Token alanı gövdede/query'de kabul edilmez (422) ve hiçbir yere yazılmaz.
"""

from __future__ import annotations

from agent_registry import store
from agent_registry.db import connection
from agent_registry.manifest import AgentManifest

from .conftest import EVAL, MANIFEST

BASE = "/v1/agents/denizbank/claim-triage"
MANIFEST_HASH = AgentManifest.model_validate(MANIFEST).sha256()


def _promoted(client) -> None:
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
    assert client.post(f"{BASE}/versions/2.3.1:promote", json={"env": "prod"}).status_code == 200


def _attest(runtime_client, run_id: str, **extra):
    body = {
        "version": "2.3.1",
        "manifest_hash": MANIFEST_HASH,
        "env": "prod",
        "run_id": run_id,
        **extra,
    }
    return runtime_client.post(f"{BASE}/attest", json=body)


def _last_event(action: str) -> dict:
    events = store.audit_events(object_type="version", object_id="denizbank/claim-triage@2.3.1")
    matching = [e for e in events if e["action"] == action]
    assert matching
    return max(matching, key=lambda e: e["id"])


def test_resolve_without_subject_is_unchanged(client):
    _promoted(client)

    assert client.get(f"{BASE}/resolve").status_code == 200

    detail = _last_event("version.resolve")["detail"]
    assert "subject" not in detail
    assert "subject_type" not in detail


def test_resolve_records_who_the_run_is_on_behalf_of(client):
    _promoted(client)

    response = client.get(
        f"{BASE}/resolve", params={"subject_type": "customer", "subject": "cust-4711"}
    )

    assert response.status_code == 200, response.text
    detail = _last_event("version.resolve")["detail"]
    assert detail["subject_type"] == "customer"
    assert detail["subject"] == "cust-4711"


def test_resolve_refuses_half_a_subject(client):
    _promoted(client)

    response = client.get(f"{BASE}/resolve", params={"subject": "cust-4711"})

    assert response.status_code == 422
    assert response.json()["error"] == "subject_pair_incomplete"


def test_resolve_refuses_a_token_in_the_query(client):
    _promoted(client)

    response = client.get(
        f"{BASE}/resolve",
        params={"subject_type": "customer", "subject": "cust-4711", "token": "eyJ.a.b"},
    )

    assert response.status_code == 422
    assert response.json()["error"] == "token_not_accepted"
    events = store.audit_events(object_type="version", object_id="denizbank/claim-triage@2.3.1")
    assert not [e for e in events if e["action"] == "version.resolve"]


def test_attest_records_subject_on_the_row_and_in_the_audit(client, runtime_client):
    _promoted(client)

    response = _attest(runtime_client, "run-subject-1", subject_type="employee", subject="emp-42")

    assert response.status_code == 200, response.text
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT subject_type, subject FROM runtime_attestation WHERE run_id = %s",
            ("run-subject-1",),
        )
        row = cur.fetchone()
    assert row == {"subject_type": "employee", "subject": "emp-42"}
    detail = _last_event("version.attest")["detail"]
    assert detail["subject_type"] == "employee"
    assert detail["subject"] == "emp-42"


def test_attest_without_subject_stores_nulls(client, runtime_client):
    _promoted(client)

    assert _attest(runtime_client, "run-subject-none").status_code == 200

    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT subject_type, subject FROM runtime_attestation WHERE run_id = %s",
            ("run-subject-none",),
        )
        row = cur.fetchone()
    assert row == {"subject_type": None, "subject": None}


def test_attest_refuses_a_half_subject(client, runtime_client):
    _promoted(client)

    response = _attest(runtime_client, "run-half", subject_type="customer")

    assert response.status_code == 422


def test_attest_refuses_a_token_field(client, runtime_client):
    _promoted(client)

    response = _attest(
        runtime_client,
        "run-token",
        subject_type="customer",
        subject="cust-4711",
        token="eyJ.a.b",
    )

    assert response.status_code == 422
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT count(*) AS n FROM runtime_attestation WHERE run_id = %s", ("run-token",)
        )
        assert cur.fetchone()["n"] == 0


def test_attest_subject_is_tenant_scoped(client, runtime_client):
    _promoted(client)

    response = runtime_client.post(
        "/v1/agents/other-tenant/claim-triage/attest",
        json={
            "version": "2.3.1",
            "manifest_hash": MANIFEST_HASH,
            "run_id": "run-other-tenant",
            "subject_type": "customer",
            "subject": "cust-4711",
        },
    )

    assert response.status_code == 403
    assert response.json()["error"] == "forbidden_tenant"
