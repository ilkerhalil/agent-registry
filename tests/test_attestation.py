"""Runtime attestation: yüklenen sürümün aktif deployment ile eşleşmesi."""

from __future__ import annotations

from agent_registry.manifest import AgentManifest

from .conftest import EVAL, MANIFEST

BASE = "/v1/agents/denizbank/claim-triage"
HASH = AgentManifest.model_validate(MANIFEST).sha256()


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
    client.post(f"{BASE}/versions", json={"manifest": MANIFEST})
    client.post(f"{BASE}/versions/2.3.1:validate", json=EVAL)
    client.post(f"{BASE}/versions/2.3.1:promote", json={"env": "prod"})


def _body(**overrides) -> dict:
    body = {"version": "2.3.1", "manifest_hash": HASH, "env": "prod", "run_id": "run-1"}
    body.update(overrides)
    return body


def test_matching_attestation_is_recorded(client, runtime_client):
    _promoted(client)

    r = runtime_client.post(f"{BASE}/attest", json=_body())

    assert r.status_code == 200
    assert r.json()["recorded"] is True


def test_hash_mismatch_is_rejected(client, runtime_client):
    _promoted(client)

    r = runtime_client.post(f"{BASE}/attest", json=_body(manifest_hash="sha256:" + "0" * 64))

    assert r.status_code == 409
    assert r.json()["error"] == "attestation_mismatch"


def test_version_mismatch_is_rejected(client, runtime_client):
    _promoted(client)

    r = runtime_client.post(f"{BASE}/attest", json=_body(version="9.9.9"))

    assert r.status_code == 409
    assert r.json()["error"] == "attestation_mismatch"


def test_duplicate_run_id_is_idempotent(client, runtime_client):
    _promoted(client)
    runtime_client.post(f"{BASE}/attest", json=_body())

    r = runtime_client.post(f"{BASE}/attest", json=_body())

    assert r.status_code == 200
    assert r.json()["recorded"] is False
    assert r.json()["reason"] == "duplicate run_id"


def test_attestation_requires_runtime_role(client):
    _promoted(client)

    r = client.post(f"{BASE}/attest", json=_body())

    assert r.status_code == 403


def test_attestation_is_tenant_scoped(client, runtime_client):
    _promoted(client)

    r = runtime_client.post("/v1/agents/other/claim-triage/attest", json=_body())

    assert r.status_code == 403


def test_attestation_is_audited(client, runtime_client, security_client):
    _promoted(client)
    runtime_client.post(f"{BASE}/attest", json=_body())

    events = security_client.get("/v1/audit?object_id=denizbank/claim-triage@2.3.1").json()

    assert any(e["action"] == "version.attest" for e in events["events"])


def test_resolve_is_audited(client, security_client):
    _promoted(client)
    client.get(f"{BASE}/resolve")

    events = security_client.get("/v1/audit?object_id=denizbank/claim-triage@2.3.1").json()

    assert any(e["action"] == "version.resolve" for e in events["events"])
