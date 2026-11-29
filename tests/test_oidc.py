"""OIDC ve güvenilen proxy mTLS kimlik doğrulaması."""

from __future__ import annotations

import time

import jwt
import pytest

from agent_registry.auth import AuthError, authenticate, principal_from_client_cert
from agent_registry.config import get_settings

SECRET = "oidc-secret"
ISSUER = "https://issuer.test"
AUDIENCE = "agent-registry"


@pytest.fixture
def oidc(monkeypatch):
    monkeypatch.setenv("OIDC_HS256_SECRET", SECRET)
    monkeypatch.setenv("OIDC_ISSUER", ISSUER)
    monkeypatch.setenv("OIDC_AUDIENCE", AUDIENCE)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _token(**overrides) -> str:
    now = int(time.time())
    claims = {
        "sub": "user-1",
        "iss": ISSUER,
        "aud": AUDIENCE,
        "exp": now + 300,
        "roles": ["publisher"],
        "tenants": ["denizbank"],
    }
    claims.update(overrides)
    return jwt.encode(claims, SECRET, algorithm="HS256")


def test_oidc_token_is_accepted(oidc):
    principal = authenticate(_token())

    assert principal.actor == "user-1"
    assert principal.roles == frozenset({"publisher"})
    assert principal.tenants == frozenset({"denizbank"})


def test_expired_token_is_rejected(oidc):
    with pytest.raises(AuthError, match="invalid token"):
        authenticate(_token(exp=int(time.time()) - 1))


def test_wrong_audience_is_rejected(oidc):
    with pytest.raises(AuthError, match="invalid token"):
        authenticate(_token(aud="someone-else"))


def test_unknown_role_is_rejected(oidc):
    with pytest.raises(AuthError, match="no known role"):
        authenticate(_token(roles=["admin"]))


def test_missing_tenant_is_rejected(oidc):
    with pytest.raises(AuthError, match="tenant"):
        authenticate(_token(tenants=[]))


def test_api_accepts_a_valid_oidc_token(oidc, anon_client):
    r = anon_client.get("/v1/agents", headers={"Authorization": f"Bearer {_token()}"})

    assert r.status_code == 200


def test_api_rejects_an_expired_oidc_token(oidc, anon_client):
    expired = _token(exp=int(time.time()) - 1)

    r = anon_client.get("/v1/agents", headers={"Authorization": f"Bearer {expired}"})

    assert r.status_code == 401
    assert r.json()["error"] == "invalid_token"


def test_client_cert_headers_are_trusted_when_enabled(monkeypatch):
    monkeypatch.setenv("TRUST_CLIENT_CERT_HEADER", "true")
    get_settings.cache_clear()

    principal = principal_from_client_cert("svc-a", "publisher,runtime", "denizbank")

    assert principal.actor == "svc-a"
    assert principal.roles == frozenset({"publisher", "runtime"})
    get_settings.cache_clear()


def test_client_cert_headers_are_ignored_by_default(monkeypatch):
    monkeypatch.delenv("TRUST_CLIENT_CERT_HEADER", raising=False)
    get_settings.cache_clear()

    with pytest.raises(AuthError, match="not enabled"):
        principal_from_client_cert("svc-a", "publisher", "denizbank")
    get_settings.cache_clear()


def test_api_uses_client_cert_headers_only_when_enabled(monkeypatch, anon_client):
    headers = {
        "X-Client-Cert-Subject": "svc-a",
        "X-Client-Cert-Roles": "publisher",
        "X-Client-Cert-Tenants": "denizbank",
    }
    assert anon_client.get("/v1/agents", headers=headers).status_code == 401

    monkeypatch.setenv("TRUST_CLIENT_CERT_HEADER", "true")
    get_settings.cache_clear()

    assert anon_client.get("/v1/agents", headers=headers).status_code == 200
    get_settings.cache_clear()
