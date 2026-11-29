"""Grant doğrulama ucu: anahtarı olmayan araçlar için."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from agent_registry.config import get_settings
from agent_registry.grants import issue_grant
from agent_registry.signers import HmacSigner

from .conftest import EVAL, MANIFEST

BASE = "/v1/agents/denizbank/claim-triage"


def _promote(client):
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


def _token(client) -> str:
    _promote(client)
    return client.get(f"{BASE}/resolve").json()["grant"]["token"]


def test_valid_grant_is_verified(client, runtime_client):
    token = _token(client)

    r = runtime_client.post("/v1/grants/verify", json={"token": token})

    assert r.status_code == 200
    body = r.json()
    assert body["agent"] == "claim-triage"
    assert body["scopes"] == sorted(MANIFEST["data_scopes"])
    assert body["audience"] == sorted(MANIFEST["tools"])


def test_audience_mismatch_is_rejected(client, runtime_client):
    token = _token(client)

    r = runtime_client.post("/v1/grants/verify", json={"token": token, "audience": "another-tool"})

    assert r.status_code == 401
    assert r.json()["error"] == "invalid_grant"


def test_tampered_grant_is_rejected(client, runtime_client):
    token = _token(client)
    tampered = token[:-1] + ("0" if token[-1] != "0" else "1")

    r = runtime_client.post("/v1/grants/verify", json={"token": tampered})

    assert r.status_code == 401


def test_grant_for_another_tenant_is_rejected(client, runtime_client):
    _promote(client)
    other = issue_grant(
        signer=HmacSigner(get_settings().registry_signing_key),
        agent="claim-triage",
        tenant="other",
        version="2.3.1",
        env="prod",
        scopes=[],
        audience=[],
        expires_at=datetime.now(UTC) + timedelta(seconds=60),
    )

    r = runtime_client.post("/v1/grants/verify", json={"token": other["token"]})

    assert r.status_code == 403
    assert r.json()["error"] == "forbidden_tenant"


def test_publisher_cannot_verify_grants(client):
    r = client.post("/v1/grants/verify", json={"token": "irrelevant"})

    assert r.status_code == 403
