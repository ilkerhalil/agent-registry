"""`docket doctor`: kurulum çalışmadan önce sorunları söyler."""

from __future__ import annotations

from agent_registry import cli
from agent_registry.config import get_settings
from agent_registry.doctor import run_doctor


def _by_name(findings):
    return {finding.name: finding for finding in findings}


def test_doctor_is_green_on_a_healthy_install(monkeypatch):
    monkeypatch.setenv("REGISTRY_SIGNING_KEY", "doctor-key-with-enough-entropy")
    get_settings.cache_clear()
    try:
        findings = _by_name(run_doctor())
    finally:
        get_settings.cache_clear()

    assert findings["signing_key"].ok is True
    assert findings["schema"].ok is True
    assert findings["frozen_agents"].ok is True
    assert all(finding.ok for finding in findings.values()), findings


def test_doctor_flags_a_missing_signing_key(monkeypatch):
    monkeypatch.delenv("REGISTRY_SIGNING_KEY", raising=False)
    monkeypatch.delenv("REGISTRY_SIGNING_KEYS", raising=False)
    get_settings.cache_clear()
    try:
        findings = _by_name(run_doctor())
    finally:
        get_settings.cache_clear()

    assert findings["signing_key"].ok is False
    assert "no signing key" in findings["signing_key"].detail


def test_doctor_flags_a_frozen_agent_as_a_state_finding(client):
    client.post(
        "/v1/agents",
        json={
            "name": "claim-triage",
            "tenant": "denizbank",
            "owner_team": "hasar-operasyon",
            "purpose": "Hasar ihbarını branşa ve uzmanlığa yönlendirir",
        },
    )
    from .conftest import SECURITY

    client.post(
        "/v1/agents/denizbank/claim-triage:freeze",
        json={"reason": "doctor check"},
        headers=SECURITY,
    )

    findings = _by_name(run_doctor())

    assert findings["frozen_agents"].ok is False
    assert "denizbank/claim-triage" in findings["frozen_agents"].detail


def test_cli_doctor_exits_non_zero_when_something_is_wrong(monkeypatch, capsys):
    monkeypatch.delenv("REGISTRY_SIGNING_KEY", raising=False)
    monkeypatch.delenv("REGISTRY_SIGNING_KEYS", raising=False)
    get_settings.cache_clear()
    try:
        code = cli.main(["doctor"])
    finally:
        get_settings.cache_clear()

    out = capsys.readouterr().out
    assert code == 1
    assert "[✗] signing_key" in out
    assert "problem(s)" in out


def _jwks_server(keys):
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            body = json.dumps(keys).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def test_doctor_sees_a_reachable_idp(monkeypatch):
    server = _jwks_server({"keys": [{"kty": "RSA", "kid": "k1", "n": "AQAB", "e": "AQAB"}]})
    try:
        monkeypatch.setenv("REGISTRY_SIGNING_KEY", "doctor-key-with-enough-entropy")
        monkeypatch.setenv("OIDC_ISSUER", "https://issuer.test")
        monkeypatch.setenv("OIDC_AUDIENCE", "agent-registry")
        monkeypatch.setenv(
            "OIDC_JWKS_URL", f"http://127.0.0.1:{server.server_address[1]}/jwks.json"
        )
        monkeypatch.setenv("OIDC_ROLES_CLAIM", "realm_access.roles")
        get_settings.cache_clear()
        findings = _by_name(run_doctor())
    finally:
        get_settings.cache_clear()
        server.shutdown()
        server.server_close()

    assert findings["oidc"].ok is True
    assert "realm_access.roles" in findings["oidc"].detail


def test_doctor_flags_an_idp_that_returns_no_keys(monkeypatch):
    server = _jwks_server({"keys": []})
    try:
        monkeypatch.setenv("REGISTRY_SIGNING_KEY", "doctor-key-with-enough-entropy")
        monkeypatch.setenv("OIDC_ISSUER", "https://issuer.test")
        monkeypatch.setenv("OIDC_AUDIENCE", "agent-registry")
        monkeypatch.setenv(
            "OIDC_JWKS_URL", f"http://127.0.0.1:{server.server_address[1]}/jwks.json"
        )
        get_settings.cache_clear()
        findings = _by_name(run_doctor())
    finally:
        get_settings.cache_clear()
        server.shutdown()
        server.server_close()

    assert findings["oidc"].ok is False
    assert "no keys" in findings["oidc"].detail


def test_doctor_asks_for_an_audience_when_jwks_is_set(monkeypatch):
    monkeypatch.setenv("REGISTRY_SIGNING_KEY", "doctor-key-with-enough-entropy")
    monkeypatch.setenv("OIDC_ISSUER", "https://issuer.test")
    monkeypatch.setenv("OIDC_JWKS_URL", "https://issuer.test/jwks.json")
    monkeypatch.delenv("OIDC_AUDIENCE", raising=False)
    get_settings.cache_clear()
    try:
        findings = _by_name(run_doctor())
    finally:
        get_settings.cache_clear()

    assert findings["oidc"].ok is False
    assert "OIDC_AUDIENCE" in findings["oidc"].detail
