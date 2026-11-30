"""Ed25519 grant'ları uçtan uca: resolve, /v1/keys ve verify."""

from __future__ import annotations

from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from agent_registry.config import get_settings
from agent_registry.runtime import AgentRuntime
from agent_registry.signers import Ed25519Signer, HmacSigner

from .conftest import EVAL, MANIFEST

BASE = "/v1/agents/denizbank/claim-triage"


def _keypair(directory: Path) -> tuple[Path, Path]:
    key = Ed25519PrivateKey.generate()
    private_path = directory / "k1.key"
    public_path = directory / "k1.pub"
    private_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    public_path.write_bytes(
        key.public_key().public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
    )
    return private_path, public_path


@pytest.fixture
def grant_keys(tmp_path, monkeypatch):
    private_path, public_path = _keypair(tmp_path)
    monkeypatch.setenv("GRANT_SIGNING_KEY_PATH", str(private_path))
    monkeypatch.setenv("GRANT_SIGNING_KEY_ID", "k1")
    get_settings.cache_clear()
    yield private_path, public_path
    get_settings.cache_clear()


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
    assert client.post(f"{BASE}/versions/2.3.1:promote", json={"env": "prod"}).status_code == 200


def test_resolve_signs_the_grant_with_ed25519(client, runtime_client, grant_keys):
    _promoted(client)

    body = client.get(f"{BASE}/resolve").json()

    assert "ed25519:k1:" in body["grant"]["token"]
    jwks = runtime_client.get("/v1/keys").json()
    assert jwks["keys"][0]["kid"] == "k1"

    verified = runtime_client.post("/v1/grants/verify", json={"token": body["grant"]["token"]})
    assert verified.status_code == 200
    assert verified.json()["agent"] == "claim-triage"


def test_sdk_verifies_the_ed25519_grant_with_a_public_key(client, grant_keys, tmp_path):
    _, public_path = grant_keys
    _promoted(client)
    body = client.get(f"{BASE}/resolve").json()
    settings = get_settings()

    runtime = AgentRuntime(
        base_url="http://registry.test",
        api_key="runtime",
        signing_key=settings.registry_signing_key,
        tenant="denizbank",
        cache_dir=tmp_path,
        verifier=HmacSigner(settings.registry_signing_key),
        grant_verifier=Ed25519Signer(public_key_path=public_path, kid="k1"),
        fetch=lambda *_: body,
    )

    agent = runtime.resolve("claim-triage")

    assert agent.grant is not None
    assert agent.grant["scopes"] == sorted(MANIFEST["data_scopes"])
