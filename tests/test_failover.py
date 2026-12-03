"""Bölge failover'ı: açık zincir, drain, tükenmiş zincir.

Sözleşme: yanıtın `region` alanı **istenen** bölgedir (imza onu kapsar); hangi
bölgenin servis ettiği `served_region` alanında ve audit kaydında görünür.
"""

from __future__ import annotations

import pytest

from agent_registry.config import get_settings

BASE = "/v1/agents/denizbank/claim-triage"


@pytest.fixture
def failover_chain(monkeypatch):
    monkeypatch.setenv("REGION_FAILOVER", '{"eu": ["us", "default"]}')
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _setup(client, region="eu"):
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
    assert (
        client.post(
            f"{BASE}/versions/2.3.1:promote", json={"env": "prod", "region": region}
        ).status_code
        == 200
    )


def test_the_chain_is_used_in_order(client, failover_chain):
    _setup(client, region="us")

    body = client.get(f"{BASE}/resolve", params={"region": "eu"}).json()

    assert body["version"] == "2.3.1"
    assert body["region"] == "eu"  # imzalanan alan: istenen bölge
    assert body["served_region"] == "us"  # gerçekte servis eden
    assert body["fallback"] is True
    assert body["region_chain"] == ["eu", "us", "default"]


def test_an_empty_chain_fails_closed_with_the_tried_regions(client, failover_chain):
    _setup(client, region="ap")

    response = client.get(f"{BASE}/resolve", params={"region": "eu"})

    assert response.status_code == 404
    assert response.json()["error"] == "no_active_deployment"
    assert response.json()["detail"]["regions_tried"] == ["eu", "us", "default"]


def test_drain_moves_traffic_to_the_next_region(client, failover_chain):
    _setup(client, region="eu")
    client.post(f"{BASE}/versions/2.3.1:promote", json={"env": "prod", "region": "us"})

    assert client.get(f"{BASE}/resolve", params={"region": "eu"}).json()["served_region"] == "eu"

    drained = client.post(f"{BASE}/deployments/prod/eu:drain")
    assert drained.status_code == 200, drained.text
    assert drained.json() == {"drained": True, "env": "prod", "region": "eu"}

    body = client.get(f"{BASE}/resolve", params={"region": "eu"}).json()
    assert body["served_region"] == "us"
    assert body["fallback"] is True


def test_draining_twice_is_a_404(client, failover_chain):
    _setup(client, region="eu")
    assert client.post(f"{BASE}/deployments/prod/eu:drain").status_code == 200
    assert client.post(f"{BASE}/deployments/prod/eu:drain").status_code == 404


def test_drain_needs_a_publisher(client, failover_chain, security_client):
    _setup(client, region="eu")
    assert security_client.post(f"{BASE}/deployments/prod/eu:drain").status_code == 403


def test_drain_is_audited(client, security_client, failover_chain):
    _setup(client, region="eu")
    client.post(f"{BASE}/deployments/prod/eu:drain")

    events = security_client.get("/v1/audit", params={"object_type": "agent"}).json()["events"]
    event = next(e for e in events if e["action"] == "deployment.drain")
    assert event["detail"] == {"env": "prod", "region": "eu"}


def test_failovers_are_counted(client, security_client, failover_chain):
    _setup(client, region="us")
    body = client.get(f"{BASE}/resolve", params={"region": "eu"}).json()
    assert body["served_region"] == "us", body

    text = security_client.get("/metrics", params={"tenant": "denizbank"}).text
    line = next(
        (
            row
            for row in text.splitlines()
            if row.startswith("agent_registry_region_failovers_total{")
            and 'tenant="denizbank"' in row
        ),
        None,
    )
    assert line is not None
    assert 'from="eu"' in line and 'to="us"' in line and line.endswith(" 1")


def test_draining_a_region_without_a_deployment_is_a_404(client, failover_chain):
    _setup(client, region="eu")
    assert client.post(f"{BASE}/deployments/prod/mars:drain").status_code == 404


from .conftest import EVAL, MANIFEST  # noqa: E402
