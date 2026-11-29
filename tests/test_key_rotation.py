"""Anahtar rotasyonu: kid'li imzalar ve çoklu doğrulama anahtarı."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from agent_registry.config import Settings
from agent_registry.manifest import AgentManifest
from agent_registry.runtime import AgentRuntime
from agent_registry.service import build_signed_payload
from agent_registry.signers import HmacSigner, SignerError, get_signer
from agent_registry.signing import sign

KEY1 = "key-one"
KEY2 = "key-two"


def test_legacy_signature_still_verifies():
    sig = sign("payload", KEY1)

    HmacSigner(KEY1).verify("payload", sig)


def test_signature_carries_key_id():
    signer = HmacSigner(KEY1, kid="k1")
    sig = signer.sign("payload")

    assert sig.startswith("hmac-sha256:k1:")
    signer.verify("payload", sig)


def test_old_signature_verifies_after_rotation():
    sig = HmacSigner(KEY1, kid="k1").sign("payload")

    rotated = HmacSigner(KEY2, kid="k2", verify_keys={"k1": KEY1, "k2": KEY2})

    rotated.verify("payload", sig)
    assert rotated.sign("payload").startswith("hmac-sha256:k2:")


def test_unknown_key_id_is_rejected():
    sig = sign("payload", KEY1, kid="k9")

    with pytest.raises(SignerError, match="unknown signing key id"):
        HmacSigner(KEY1, kid="k1").verify("payload", sig)


def test_get_signer_uses_active_key_id(monkeypatch):
    monkeypatch.setenv("REGISTRY_SIGNING_KEY", "")
    monkeypatch.setenv("REGISTRY_SIGNING_KEY_ID", "k2")
    monkeypatch.setenv("REGISTRY_SIGNING_KEYS", '{"k1": "one", "k2": "two"}')
    settings = Settings(_env_file=None)

    signer = get_signer(settings)

    assert isinstance(signer, HmacSigner)
    assert signer.kid == "k2"
    assert signer.verify_keys == {"k1": "one", "k2": "two"}


def test_get_signer_rejects_unknown_active_key(monkeypatch):
    monkeypatch.setenv("REGISTRY_SIGNING_KEY", "")
    monkeypatch.setenv("REGISTRY_SIGNING_KEY_ID", "k3")
    monkeypatch.setenv("REGISTRY_SIGNING_KEYS", '{"k1": "one"}')
    settings = Settings(_env_file=None)

    with pytest.raises(SignerError, match="active signing key id"):
        get_signer(settings)


def test_runtime_verifies_a_manifest_signed_with_the_old_key(tmp_path):
    tenant = "denizbank"
    manifest = {
        "agent": "claim-triage",
        "version": "1.0.0",
        "owner": "hasar-operasyon",
        "tenant": tenant,
        "purpose": "aaaaaaaaaaaa",
        "model_policy": {"primary": "m", "budget_usd_per_task": 0.1, "max_latency_p95_ms": 100},
        "evals": {"suite": "s", "min_success_rate": 0.9},
        "sla": {"availability": 99.0, "fallback": "human"},
    }
    expires_at = (datetime.now(UTC) + timedelta(seconds=300)).isoformat()
    manifest_hash = AgentManifest.model_validate(manifest).sha256()
    body = build_signed_payload(
        agent="claim-triage",
        tenant=tenant,
        version="1.0.0",
        env="prod",
        manifest_hash=manifest_hash,
        expires_at=expires_at,
    )
    payload = {
        "agent": "claim-triage",
        "tenant": tenant,
        "version": "1.0.0",
        "env": "prod",
        "manifest": manifest,
        "manifest_hash": manifest_hash,
        "signature": sign(body, KEY1, kid="k1"),
        "expires_at": expires_at,
    }

    runtime = AgentRuntime(
        base_url="http://registry.test",
        api_key="runtime-key",
        tenant=tenant,
        cache_dir=tmp_path,
        fetch=lambda *_: payload,
        signing_keys={"k1": KEY1, "k2": KEY2},
        key_id="k2",
    )

    agent = runtime.resolve("claim-triage")

    assert agent.version == "1.0.0"
