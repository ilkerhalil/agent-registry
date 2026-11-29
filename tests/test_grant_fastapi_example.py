"""Araç tarafı grant bağımlılığı örneği."""

from __future__ import annotations

import importlib.util
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from agent_registry.grants import issue_grant
from agent_registry.signers import HmacSigner

ROOT = Path(__file__).resolve().parents[1]


def _load_example():
    path = ROOT / "examples" / "grant_fastapi.py"
    spec = importlib.util.spec_from_file_location("grant_fastapi_example", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _token(*, scopes=None, audience=None, expires_in=60) -> str:
    key = os.environ["REGISTRY_SIGNING_KEY"]
    grant = issue_grant(
        signer=HmacSigner(key),
        agent="claim-triage",
        tenant="denizbank",
        version="2.3.1",
        env="prod",
        scopes=scopes if scopes is not None else ["claims:read"],
        audience=audience if audience is not None else ["claims-service"],
        expires_at=datetime.now(UTC) + timedelta(seconds=expires_in),
    )
    return grant["token"]


def test_example_accepts_a_grant_with_the_required_scope():
    module = _load_example()
    client = TestClient(module.app)

    r = client.get("/claims", headers={"X-Agent-Grant": _token()})

    assert r.status_code == 200
    assert r.json() == {"tenant": "denizbank", "agent": "claim-triage"}


def test_example_rejects_a_missing_grant():
    module = _load_example()
    client = TestClient(module.app)

    assert client.get("/claims").status_code == 401


def test_example_rejects_a_grant_without_the_scope():
    module = _load_example()
    client = TestClient(module.app)

    r = client.get("/claims", headers={"X-Agent-Grant": _token(scopes=["branches:read"])})

    assert r.status_code == 403
    assert "claims:read" in r.json()["detail"]


def test_example_rejects_another_audience():
    module = _load_example()
    client = TestClient(module.app)

    r = client.get("/claims", headers={"X-Agent-Grant": _token(audience=["branch-service"])})

    assert r.status_code == 401
