"""JWKS tabanlı OIDC: gerçek bir JWKS ucu ve RS256 token."""

from __future__ import annotations

import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from agent_registry.auth import authenticate
from agent_registry.config import get_settings

ISSUER = "https://jwks-issuer.test"
AUDIENCE = "agent-registry"


def _b64url_int(value: int) -> str:
    length = (value.bit_length() + 7) // 8
    raw = value.to_bytes(length, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


class _JwksHandler(BaseHTTPRequestHandler):
    jwks: dict = {}

    def do_GET(self):  # noqa: N802 - BaseHTTPRequestHandler sözleşmesi
        body = json.dumps(self.jwks).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # noqa: D401 - gürültüyü kapat
        return


@pytest.fixture
def jwks_server(monkeypatch):
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    numbers = private_key.public_key().public_numbers()
    _JwksHandler.jwks = {
        "keys": [
            {
                "kty": "RSA",
                "kid": "test-key",
                "use": "sig",
                "alg": "RS256",
                "n": _b64url_int(numbers.n),
                "e": _b64url_int(numbers.e),
            }
        ]
    }
    server = ThreadingHTTPServer(("127.0.0.1", 0), _JwksHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    monkeypatch.setenv("OIDC_JWKS_URL", f"http://127.0.0.1:{server.server_address[1]}/jwks.json")
    monkeypatch.setenv("OIDC_ISSUER", ISSUER)
    monkeypatch.setenv("OIDC_AUDIENCE", AUDIENCE)
    get_settings.cache_clear()

    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    try:
        yield private_pem
    finally:
        server.shutdown()
        server.server_close()
        get_settings.cache_clear()


def _token(private_pem) -> str:
    claims = {
        "sub": "jwks-user",
        "iss": ISSUER,
        "aud": AUDIENCE,
        "exp": 4_102_444_800,  # 2100
        "roles": ["publisher"],
        "tenants": ["denizbank"],
    }
    return jwt.encode(claims, private_pem, algorithm="RS256", headers={"kid": "test-key"})


def test_jwks_token_is_accepted(jwks_server):
    principal = authenticate(_token(jwks_server))

    assert principal.actor == "jwks-user"
    assert principal.roles == frozenset({"publisher"})
    assert principal.tenants == frozenset({"denizbank"})


def test_jwks_token_authorises_an_api_call(jwks_server, anon_client):
    r = anon_client.get("/v1/agents", headers={"Authorization": f"Bearer {_token(jwks_server)}"})

    assert r.status_code == 200
    assert r.json()["agents"] == []
