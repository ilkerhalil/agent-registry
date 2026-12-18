"""Geçit uyum paketi örneği: GateCheck kararını HTTP durumuna çevirir."""

from __future__ import annotations

import importlib.util
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from docket.gateway import GateCheck
from fastapi.testclient import TestClient

from agent_registry.grants import issue_grant
from agent_registry.signers import HmacSigner

ROOT = Path(__file__).resolve().parents[1]
TENANT = "denizbank"
AGENT = "claim-triage"


class _Clock:
    def __init__(self) -> None:
        self.now = 500.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class _Registry:
    def __init__(self) -> None:
        self.changes: list[dict] = []
        self.fail = False

    def fetch(self, url: str, _key: str, _timeout: float) -> dict:
        assert "/v1/revocations" in url, url
        if self.fail:
            raise OSError("registry unreachable")
        since = int(url.split("since=")[1].split("&")[0])
        return {
            "cursor": max([c["id"] for c in self.changes], default=0),
            "changes": [c for c in self.changes if c["id"] > since],
        }


def _load_example():
    path = ROOT / "examples" / "gateway_adapter.py"
    spec = importlib.util.spec_from_file_location("gateway_adapter_example", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _token(*, scopes=("claims:read",), audience=("claim_read",), expires_in=300) -> str:
    key = os.environ["REGISTRY_SIGNING_KEY"]
    grant = issue_grant(
        signer=HmacSigner(key),
        agent=AGENT,
        tenant=TENANT,
        version="2.3.1",
        env="prod",
        scopes=list(scopes),
        audience=list(audience),
        expires_at=datetime.now(UTC) + timedelta(seconds=expires_in),
    )
    return grant["token"]


def _client(registry: _Registry, clock: _Clock | None = None) -> TestClient:
    module = _load_example()
    gate = GateCheck(
        base_url="http://registry.invalid",
        api_key="k",
        tenant=TENANT,
        agent=AGENT,
        grant_verifier=HmacSigner(os.environ["REGISTRY_SIGNING_KEY"]),
        fetch=registry.fetch,
        clock=clock or _Clock(),
        ttl_seconds=5,
        max_stale_seconds=30,
    )
    return TestClient(module.build_app(gate))


def _body(**extra) -> dict:
    body = {"tool": "claim_read", "grant": _token(), "required_scopes": ["claims:read"]}
    body.update(extra)
    return body


def test_the_example_allows_a_covered_call():
    response = _client(_Registry()).post("/call", json=_body())

    assert response.status_code == 200
    assert response.json()["allowed"] is True
    assert response.json()["context"]["tool"] == "claim_read"


def test_the_example_answers_423_for_a_frozen_agent():
    registry = _Registry()
    registry.changes = [{"id": 1, "tenant": TENANT, "name": AGENT, "frozen": True}]

    response = _client(registry).post("/call", json=_body())

    assert response.status_code == 423
    assert "frozen" in response.json()["detail"]["reason"]


def test_the_example_answers_403_for_a_grant_for_another_tool():
    response = _client(_Registry()).post("/call", json=_body(tool="branch_assign"))

    assert response.status_code == 403


def test_the_example_hands_the_context_to_the_policy_and_refuses_a_tainted_write():
    response = _client(_Registry()).post(
        "/call",
        json=_body(
            tool="branch_assign",
            grant=_token(scopes=["branches:write"], audience=["branch_assign"]),
            required_scopes=["branches:write"],
            context={"tainted": True, "approval_ids": []},
        ),
    )

    assert response.status_code == 403
    assert response.json()["detail"]["reason"] == "policy denied"
    assert response.json()["detail"]["context"]["tainted"] is True


def test_the_example_allows_a_tainted_write_with_an_approval():
    response = _client(_Registry()).post(
        "/call",
        json=_body(
            tool="branch_assign",
            grant=_token(scopes=["branches:write"], audience=["branch_assign"]),
            required_scopes=["branches:write"],
            context={"tainted": True, "approval_ids": ["appr-1"]},
        ),
    )

    assert response.status_code == 200


def test_the_example_fails_closed_when_the_registry_disappears():
    registry = _Registry()
    clock = _Clock()
    client = _client(registry, clock)
    assert client.post("/call", json=_body()).status_code == 200

    registry.fail = True
    clock.advance(31)

    response = client.post("/call", json=_body())
    assert response.status_code == 503
    assert "revocation state unknown" in response.json()["detail"]["reason"]
