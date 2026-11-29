"""Eval artefaktı: terfi sırasında geri okuma ve kanıt ucu."""

from __future__ import annotations

from agent_registry import store
from agent_registry.artifacts import FileSystemStore, canonical_bytes
from agent_registry.config import get_settings

from .conftest import EVAL, MANIFEST

BASE = "/v1/agents/denizbank/claim-triage"


def _registered(client):
    client.post(
        "/v1/agents",
        json={
            "name": "claim-triage",
            "tenant": "denizbank",
            "owner_team": "hasar-operasyon",
            "purpose": "Hasar ihbarını branşa ve uzmanlığa yönlendirir",
        },
    )


def _validated(client):
    _registered(client)
    client.post(f"{BASE}/versions", json={"manifest": MANIFEST})
    client.post(f"{BASE}/versions/2.3.1:validate", json=EVAL)


def test_eval_endpoint_returns_verified_evidence(client):
    _validated(client)

    r = client.get(f"{BASE}/versions/2.3.1/eval")

    assert r.status_code == 200
    body = r.json()
    assert body["suite"] == EVAL["suite"]
    assert body["eval_result"]["success_rate"] == EVAL["success_rate"]
    assert body["artifact"].startswith("sha256:")
    assert body["artifact_verified"] is True


def test_eval_endpoint_404_without_eval(client):
    _registered(client)
    client.post(f"{BASE}/versions", json={"manifest": MANIFEST})

    r = client.get(f"{BASE}/versions/2.3.1/eval")

    assert r.status_code == 404
    assert r.json()["error"] == "eval_not_found"


def test_eval_endpoint_is_tenant_scoped(security_client):
    r = security_client.get("/v1/agents/other/claim-triage/versions/2.3.1/eval")

    assert r.status_code == 404
    assert r.json()["error"] == "agent_not_found"


def test_tampered_artifact_blocks_promotion(client):
    _validated(client)
    agent = store.get_agent("denizbank", "claim-triage")
    version = store.get_version(agent["id"], "2.3.1")
    artifacts = FileSystemStore(get_settings().artifact_dir)
    path = artifacts._path(version["eval_artifact"])
    original = path.read_bytes()
    try:
        path.write_bytes(canonical_bytes({"success_rate": 0.999}))

        r = client.post(f"{BASE}/versions/2.3.1:promote", json={"env": "prod"})

        assert r.status_code == 409
        assert r.json()["error"] == "gate_failed"
        assert "eval_artifact" in r.json()["message"]
    finally:
        # Artefakt deposu oturum boyunca paylaşılıyor: testi kirletme.
        path.write_bytes(original)
