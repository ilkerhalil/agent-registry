"""Bölge bazlı resolve ve canary dağıtım."""

from __future__ import annotations

import pytest

from agent_registry.config import get_settings
from agent_registry.manifest import AgentManifest

from .conftest import EVAL, MANIFEST

BASE = "/v1/agents/denizbank/claim-triage"


def _register(client):
    client.post(
        "/v1/agents",
        json={
            "name": "claim-triage",
            "tenant": "denizbank",
            "owner_team": "hasar-operasyon",
            "purpose": "Hasar ihbarını branşa ve uzmanlığa yönlendirir",
        },
    )


def _version(client):
    client.post(f"{BASE}/versions", json={"manifest": MANIFEST})
    assert client.post(f"{BASE}/versions/2.3.1:validate", json=EVAL).status_code == 200


def _promote(client, region="default", weight=0):
    return client.post(
        f"{BASE}/versions/2.3.1:promote",
        json={"env": "prod", "region": region, "canary_weight": weight},
    )


def test_regions_are_independent(client):
    _register(client)
    _version(client)
    assert _promote(client, region="eu").status_code == 200

    eu = client.get(f"{BASE}/resolve", params={"region": "eu"})
    us = client.get(f"{BASE}/resolve", params={"region": "us"})

    assert eu.status_code == 200
    assert eu.json()["region"] == "eu"
    assert us.status_code == 404
    assert us.json()["error"] == "no_active_deployment"


def test_canary_needs_a_routing_key_and_respects_weight(client):
    _register(client)
    _version(client)
    assert _promote(client, region="eu").status_code == 200

    client.post(f"{BASE}/versions", json={"manifest": dict(MANIFEST, version="2.4.0")})
    client.post(f"{BASE}/versions/2.4.0:validate", json=EVAL)
    canary = client.post(
        f"{BASE}/versions/2.4.0:promote",
        json={"env": "prod", "region": "eu", "canary_weight": 100},
    )
    assert canary.status_code == 200, canary.text
    assert canary.json()["state"] == "canary"

    default = client.get(f"{BASE}/resolve", params={"region": "eu"}).json()
    routed = client.get(f"{BASE}/resolve", params={"region": "eu", "routing_key": "user-1"}).json()

    assert default["version"] == "2.3.1"
    assert default["canary"] is False
    assert routed["version"] == "2.4.0"
    assert routed["canary"] is True


def test_canary_routing_is_deterministic(client):
    _register(client)
    _version(client)
    _promote(client, region="eu")
    client.post(f"{BASE}/versions", json={"manifest": dict(MANIFEST, version="2.4.0")})
    client.post(f"{BASE}/versions/2.4.0:validate", json=EVAL)
    client.post(
        f"{BASE}/versions/2.4.0:promote",
        json={"env": "prod", "region": "eu", "canary_weight": 50},
    )

    first = client.get(
        f"{BASE}/resolve", params={"region": "eu", "routing_key": "stable-user"}
    ).json()
    second = client.get(
        f"{BASE}/resolve", params={"region": "eu", "routing_key": "stable-user"}
    ).json()

    assert first["version"] == second["version"]


def test_canary_does_not_change_the_active_version(client):
    _register(client)
    _version(client)
    _promote(client, region="eu")
    client.post(f"{BASE}/versions", json={"manifest": dict(MANIFEST, version="2.4.0")})
    client.post(f"{BASE}/versions/2.4.0:validate", json=EVAL)
    client.post(
        f"{BASE}/versions/2.4.0:promote",
        json={"env": "prod", "region": "eu", "canary_weight": 10},
    )

    body = client.get(f"{BASE}/resolve", params={"region": "eu"}).json()

    assert body["version"] == "2.3.1"


def test_canary_version_can_be_attested(client, runtime_client):
    _register(client)
    _version(client)
    _promote(client, region="eu")
    canary_manifest = dict(MANIFEST, version="2.4.0")
    client.post(f"{BASE}/versions", json={"manifest": canary_manifest})
    client.post(f"{BASE}/versions/2.4.0:validate", json=EVAL)
    client.post(
        f"{BASE}/versions/2.4.0:promote",
        json={"env": "prod", "region": "eu", "canary_weight": 50},
    )

    r = runtime_client.post(
        f"{BASE}/attest",
        json={
            "version": "2.4.0",
            "manifest_hash": AgentManifest.model_validate(canary_manifest).sha256(),
            "env": "prod",
            "region": "eu",
            "run_id": "canary-run",
        },
    )

    assert r.status_code == 200, r.text
    assert r.json()["recorded"] is True


@pytest.fixture
def region_fallback(monkeypatch):
    monkeypatch.setenv("REGION_FALLBACK", "true")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_region_fallback_serves_the_default_region_when_enabled(client, region_fallback):
    _register(client)
    _version(client)
    _promote(client, region="default")

    body = client.get(f"{BASE}/resolve", params={"region": "us"}).json()

    assert body["version"] == "2.3.1"
    assert body["region"] == "us"
    assert body["fallback"] is True


def test_region_fallback_attestation_matches_the_default_region(
    client, runtime_client, region_fallback
):
    _register(client)
    _version(client)
    _promote(client, region="default")

    r = runtime_client.post(
        f"{BASE}/attest",
        json={
            "version": "2.3.1",
            "manifest_hash": AgentManifest.model_validate(MANIFEST).sha256(),
            "env": "prod",
            "region": "us",
            "run_id": "fallback-run",
        },
    )

    assert r.status_code == 200, r.text


def test_canary_weight_is_bounded(client):
    _register(client)
    _version(client)

    r = client.post(
        f"{BASE}/versions/2.3.1:promote",
        json={"env": "prod", "region": "eu", "canary_weight": 101},
    )

    assert r.status_code == 422
