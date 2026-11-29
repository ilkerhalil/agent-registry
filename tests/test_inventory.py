"""Envanter: filtreler ve sayfalama."""

from __future__ import annotations

from psycopg.types.json import Jsonb

from agent_registry import store
from agent_registry.db import pool
from agent_registry.manifest import AgentManifest

from .conftest import MANIFEST


def _agent(client, name, owner="hasar-operasyon"):
    return client.post(
        "/v1/agents",
        json={
            "name": name,
            "tenant": "denizbank",
            "owner_team": owner,
            "purpose": "Hasar ihbarını branşa ve uzmanlığa yönlendirir",
        },
    )


def test_inventory_paginates(client):
    _agent(client, "alpha-agent")
    _agent(client, "beta-agent")

    first = client.get("/v1/agents", params={"limit": 1}).json()
    second = client.get("/v1/agents", params={"limit": 1, "offset": 1}).json()

    assert first["total"] == 2
    assert len(first["agents"]) == 1
    assert first["agents"][0]["name"] != second["agents"][0]["name"]


def test_inventory_filters_by_owner(client):
    _agent(client, "alpha-agent", owner="hasar-operasyon")
    _agent(client, "beta-agent", owner="platform")

    body = client.get("/v1/agents", params={"owner": "platform"}).json()

    assert body["total"] == 1
    assert [a["name"] for a in body["agents"]] == ["beta-agent"]


def test_inventory_stale_filter(client):
    _agent(client, "alpha-agent")
    agent = store.get_agent("denizbank", "alpha-agent")
    with pool().connection() as conn:
        conn.execute(
            """INSERT INTO agent_version
                 (agent_id, semver, manifest_json, manifest_hash, created_by,
                  state, state_changed_at)
               VALUES (%s, '1.0.0', %s, %s, 'test', 'active', now() - interval '100 days')""",
            (
                agent["id"],
                Jsonb(MANIFEST),
                AgentManifest.model_validate(MANIFEST).sha256(),
            ),
        )
        conn.commit()

    stale = client.get("/v1/agents", params={"stale": "true"}).json()
    fresh = client.get("/v1/agents", params={"stale": "false"}).json()

    assert [a["name"] for a in stale["agents"]] == ["alpha-agent"]
    assert fresh["total"] == 0


def test_inventory_limit_is_bounded(client):
    r = client.get("/v1/agents", params={"limit": 1000})

    assert r.status_code == 422
