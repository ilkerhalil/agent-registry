"""Ajan emekliliği ve sahipsiz artefakt temizliği."""

from __future__ import annotations

from types import SimpleNamespace

from agent_registry import cli, store
from agent_registry.artifacts import FileSystemStore, canonical_bytes

from .conftest import EVAL, MANIFEST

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
    client.post(f"{BASE}/versions", json={"manifest": MANIFEST})
    client.post(f"{BASE}/versions/2.3.1:validate", json=EVAL)
    client.post(f"{BASE}/versions/2.3.1:promote", json={"env": "prod"})


def test_retire_stops_deployments_and_blocks_resolve(client):
    _promoted(client)
    assert client.get(f"{BASE}/resolve").status_code == 200

    r = client.post(f"{BASE}:retire")

    assert r.status_code == 200
    assert r.json()["name"] == "claim-triage"
    assert client.get(f"{BASE}/resolve").status_code == 404
    assert client.get(f"{BASE}/resolve").json()["error"] == "agent_retired"


def test_retired_agent_cannot_open_a_version(client):
    _promoted(client)
    client.post(f"{BASE}:retire")

    r = client.post(f"{BASE}/versions", json={"manifest": dict(MANIFEST, version="2.4.0")})

    assert r.status_code == 409
    assert r.json()["error"] == "agent_retired"


def test_retired_agent_cannot_be_promoted(client):
    _promoted(client)
    client.post(f"{BASE}/versions", json={"manifest": dict(MANIFEST, version="2.4.0")})
    client.post(f"{BASE}/versions/2.4.0:validate", json=EVAL)
    client.post(f"{BASE}:retire")

    r = client.post(f"{BASE}/versions/2.4.0:promote", json={"env": "prod"})

    assert r.status_code == 409
    assert r.json()["error"] == "agent_retired"


def test_retire_twice_is_rejected(client):
    _promoted(client)
    assert client.post(f"{BASE}:retire").status_code == 200

    r = client.post(f"{BASE}:retire")

    assert r.status_code == 409
    assert r.json()["error"] == "agent_already_retired"


def test_retire_requires_publisher_role(runtime_client):
    r = runtime_client.post(f"{BASE}:retire")

    assert r.status_code == 403


def test_retire_is_audited(client, security_client):
    _promoted(client)
    client.post(f"{BASE}:retire")

    events = security_client.get(
        "/v1/audit?object_type=agent&object_id=denizbank/claim-triage"
    ).json()
    assert any(e["action"] == "agent.retire" for e in events["events"])


def test_gc_artifacts_removes_only_unreferenced(tmp_path, monkeypatch, capsys):
    artifacts = FileSystemStore(tmp_path)
    kept = artifacts.put(canonical_bytes({"suite": "kept"}))
    orphan = artifacts.put(canonical_bytes({"suite": "orphan"}))

    monkeypatch.setattr(cli, "get_settings", lambda: SimpleNamespace(artifact_dir=str(tmp_path)))
    monkeypatch.setattr(store, "referenced_artifacts", lambda: {kept})

    assert cli.main(["gc-artifacts", "--dry-run"]) == 0
    assert "would delete 1 artifact" in capsys.readouterr().out
    assert artifacts.exists(kept)
    assert artifacts.exists(orphan)

    assert cli.main(["gc-artifacts"]) == 0
    assert "deleted 1 artifact" in capsys.readouterr().out
    assert artifacts.exists(kept)
    assert not artifacts.exists(orphan)
