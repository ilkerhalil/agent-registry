"""Rollback: hedef sürümün manifestinden yeni bir sürüm açılır ve terfi eder."""

from __future__ import annotations

from agent_registry import store

from .conftest import EVAL, MANIFEST

BASE = "/v1/agents/denizbank/claim-triage"


def _register(client):
    return client.post(
        "/v1/agents",
        json={
            "name": "claim-triage",
            "tenant": "denizbank",
            "owner_team": "hasar-operasyon",
            "purpose": "Hasar ihbarını branşa ve uzmanlığa yönlendirir",
        },
    )


def _version(client, version):
    return client.post(f"{BASE}/versions", json={"manifest": dict(MANIFEST, version=version)})


def _activate(client, version):
    client.post(f"{BASE}/versions/{version}:validate", json=EVAL)
    return client.post(f"{BASE}/versions/{version}:promote", json={"env": "prod"})


def _setup(client):
    _register(client)
    _version(client, "2.3.1")
    assert _activate(client, "2.3.1").status_code == 200
    _version(client, "2.4.0")
    assert _activate(client, "2.4.0").status_code == 200


def test_rollback_opens_a_new_version_and_activates_it(client):
    _setup(client)

    r = client.post(f"{BASE}/versions/2.3.1:rollback", json={"env": "prod"})

    assert r.status_code == 200, r.text
    body = r.json()
    assert body["rolled_back_from"] == "2.3.1"
    assert body["semver"] == "2.4.1"
    assert body["state"] == "active"
    assert client.get(f"{BASE}/resolve").json()["version"] == "2.4.1"


def test_rollback_keeps_old_rows_untouched(client):
    _setup(client)

    client.post(f"{BASE}/versions/2.3.1:rollback", json={"env": "prod"})

    agent = store.get_agent("denizbank", "claim-triage")
    states = {v["semver"]: v["state"] for v in store.list_versions(agent["id"])}
    assert states["2.3.1"] == "deprecated"
    assert states["2.4.0"] == "deprecated"
    assert states["2.4.1"] == "active"


def test_rollback_to_active_version_is_rejected(client):
    _setup(client)

    r = client.post(f"{BASE}/versions/2.4.0:rollback", json={"env": "prod"})

    assert r.status_code == 409
    assert r.json()["error"] == "already_active"


def test_rollback_unknown_version_is_404(client):
    _setup(client)

    r = client.post(f"{BASE}/versions/9.9.9:rollback", json={"env": "prod"})

    assert r.status_code == 404
    assert r.json()["error"] == "version_not_found"


def test_rollback_without_eval_is_rejected(client):
    _register(client)
    _version(client, "1.0.0")
    agent = store.get_agent("denizbank", "claim-triage")
    version = store.get_version(agent["id"], "1.0.0")
    # Kanıtsız bir sürüm geri alınamaz (durumu rollback'e uygun hale getir).
    store.set_state(version["id"], "deprecated")

    r = client.post(f"{BASE}/versions/1.0.0:rollback", json={"env": "prod"})

    assert r.status_code == 409
    assert r.json()["error"] == "no_eval_to_rollback"


def test_rollback_is_audited(client, security_client):
    _setup(client)

    client.post(f"{BASE}/versions/2.3.1:rollback", json={"env": "prod"})

    events = security_client.get("/v1/audit?object_id=denizbank/claim-triage@2.4.1").json()
    assert any(e["action"] == "version.rollback" for e in events["events"])


def test_rollback_requires_publisher_role(runtime_client):
    r = runtime_client.post(f"{BASE}/versions/1.0.0:rollback", json={"env": "prod"})

    assert r.status_code == 403
