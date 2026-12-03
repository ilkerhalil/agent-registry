"""Kapsam bazlı kısa ömürlü grant."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from agent_registry.config import get_settings
from agent_registry.grants import GrantError, issue_grant, require_scopes, verify_grant
from agent_registry.manifest import AgentManifest
from agent_registry.runtime import AgentRuntime, ResolutionError
from agent_registry.service import build_signed_payload
from agent_registry.signers import HmacSigner
from agent_registry.signing import sign

from .conftest import EVAL, MANIFEST

BASE = "/v1/agents/denizbank/claim-triage"
KEY = "grant-key"
TENANT = "denizbank"


def _signer() -> HmacSigner:
    return HmacSigner(KEY)


def _grant(*, agent="claim-triage", expires_in=60, scopes=None):
    return issue_grant(
        signer=_signer(),
        agent=agent,
        tenant=TENANT,
        version="2.3.1",
        env="prod",
        scopes=scopes or MANIFEST["data_scopes"],
        audience=MANIFEST["tools"],
        expires_at=datetime.now(UTC) + timedelta(seconds=expires_in),
    )


def test_grant_roundtrip_carries_scopes():
    payload = verify_grant(_grant()["token"], _signer())

    assert payload["agent"] == "claim-triage"
    assert payload["scopes"] == sorted(MANIFEST["data_scopes"])


def test_grant_carries_the_manifest_audience():
    payload = verify_grant(_grant()["token"], _signer())

    assert payload["audience"] == sorted(MANIFEST["tools"])


def test_verify_grant_checks_audience():
    token = _grant()["token"]

    assert verify_grant(token, _signer(), audience=MANIFEST["tools"][0])["agent"] == (
        "claim-triage"
    )
    with pytest.raises(GrantError, match="audience"):
        verify_grant(token, _signer(), audience="another-tool")


def test_require_scopes_is_fail_closed():
    grant = verify_grant(_grant()["token"], _signer())

    require_scopes(grant, *MANIFEST["data_scopes"])
    with pytest.raises(GrantError, match="missing scopes"):
        require_scopes(grant, "salaries:read")


def test_tampered_grant_is_rejected():
    token = _grant()["token"]
    encoded, signature = token.rsplit(".", 1)
    flipped = signature[:-1] + ("0" if signature[-1] != "0" else "1")

    with pytest.raises(GrantError, match="signature"):
        verify_grant(encoded + "." + flipped, _signer())


def test_expired_grant_is_rejected():
    with pytest.raises(GrantError, match="expired"):
        verify_grant(_grant(expires_in=-1)["token"], _signer())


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


def test_resolve_returns_a_verifiable_grant(client):
    _promoted(client)

    body = client.get(f"{BASE}/resolve").json()
    payload = verify_grant(body["grant"]["token"], HmacSigner(get_settings().registry_signing_key))

    assert body["grant"]["scopes"] == sorted(MANIFEST["data_scopes"])
    assert payload["version"] == "2.3.1"
    assert payload["tenant"] == TENANT


def _runtime_payload(*, grant_agent="claim-triage"):
    expires_at = (datetime.now(UTC) + timedelta(seconds=300)).isoformat()
    manifest_hash = AgentManifest.model_validate(MANIFEST).sha256()
    body = build_signed_payload(
        agent="claim-triage",
        tenant=TENANT,
        version="2.3.1",
        env="prod",
        manifest_hash=manifest_hash,
        expires_at=expires_at,
    )
    return {
        "agent": "claim-triage",
        "tenant": TENANT,
        "version": "2.3.1",
        "env": "prod",
        "manifest": MANIFEST,
        "manifest_hash": manifest_hash,
        "signature": sign(body, KEY),
        "expires_at": expires_at,
        "grant": _grant(agent=grant_agent),
    }


def _runtime(tmp_path, payload):
    return AgentRuntime(
        base_url="http://registry.test",
        api_key="runtime",
        signing_key=KEY,
        tenant=TENANT,
        cache_dir=tmp_path,
        fetch=lambda *_: payload,
    )


def test_runtime_accepts_a_matching_grant(tmp_path):
    agent = _runtime(tmp_path, _runtime_payload()).resolve("claim-triage")

    assert agent.grant is not None
    assert agent.grant["scopes"] == sorted(MANIFEST["data_scopes"])


def test_runtime_exposes_the_raw_grant_token_for_per_call_verification(tmp_path):
    """Çalıştırma katmanı kapsamı her araç çağrısında yeniden doğrulayabilmeli."""
    agent = _runtime(tmp_path, _runtime_payload()).resolve("claim-triage")

    assert agent.grant_token is not None
    payload = verify_grant(agent.grant_token, _signer())
    assert payload["scopes"] == sorted(MANIFEST["data_scopes"])
    # Ham token imzalı olmalı: gövde + "." + imza.
    assert len(agent.grant_token.rsplit(".", 1)) == 2


def test_runtime_rejects_a_grant_for_another_agent(tmp_path):
    payload = _runtime_payload(grant_agent="other-agent")

    with pytest.raises(ResolutionError, match="grant"):
        _runtime(tmp_path, payload).resolve("claim-triage")
