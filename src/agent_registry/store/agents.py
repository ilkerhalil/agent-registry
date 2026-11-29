"""Ajan kaydı ve envanter."""

from typing import Any

from ..db import connection
from .common import _one


def insert_agent(
    *,
    name: str,
    tenant: str,
    owner_team: str,
    purpose: str,
    criticality: str,
    data_classification: str,
) -> dict:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """INSERT INTO agent
                 (name, tenant, owner_team, purpose, criticality, data_classification)
               VALUES (%s, %s, %s, %s, %s, %s)
               RETURNING id, name, tenant, owner_team, purpose, created_at""",
            (name, tenant, owner_team, purpose, criticality, data_classification),
        )
        return cur.fetchone()


def get_agent(tenant: str, name: str) -> dict | None:
    with connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM agent WHERE tenant = %s AND name = %s", (tenant, name))
        return _one(cur)


def retire_agent(tenant: str, name: str) -> dict | None:
    """Ajanı emekliye ayırır; zaten emekliyse None döner (yarış güvenli)."""
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE agent SET retired_at = now() "
            "WHERE tenant = %s AND name = %s AND retired_at IS NULL "
            "RETURNING retired_at",
            (tenant, name),
        )
        return cur.fetchone()


def stop_agent_deployments(agent_id: int) -> None:
    """Ajanın tüm ortamlardaki aktif deployment'larını kapatır."""
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE deployment SET status = 'stopped' WHERE agent_id = %s AND status = 'active'",
            (agent_id,),
        )


_AGENT_FROM = """FROM agent a
                 LEFT JOIN agent_version v ON v.agent_id = a.id AND v.state = 'active'"""


def _agent_filters(
    tenant: str | None, owner: str | None, stale: bool | None
) -> tuple[str, list[Any]]:
    clauses = ["1 = 1"]
    params: list[Any] = []
    if tenant:
        clauses.append("a.tenant = %s")
        params.append(tenant)
    if owner:
        clauses.append("a.owner_team = %s")
        params.append(owner)
    if stale is True:
        clauses.append("(v.id IS NOT NULL AND v.state_changed_at < now() - interval '90 days')")
    elif stale is False:
        clauses.append("(v.id IS NULL OR v.state_changed_at >= now() - interval '90 days')")
    return " AND ".join(clauses), params


def list_agents(
    tenant: str | None = None,
    owner: str | None = None,
    stale: bool | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[dict]:
    where, params = _agent_filters(tenant, owner, stale)
    sql = f"""SELECT a.id, a.name, a.tenant, a.owner_team, a.purpose, a.retired_at,
                     v.semver AS active_version, v.created_at AS active_since
              {_AGENT_FROM}
              WHERE {where}
              ORDER BY a.tenant, a.name
              LIMIT %s OFFSET %s"""
    with connection() as conn, conn.cursor() as cur:
        cur.execute(sql, [*params, limit, offset])
        return cur.fetchall()


def count_agents(
    tenant: str | None = None, owner: str | None = None, stale: bool | None = None
) -> int:
    where, params = _agent_filters(tenant, owner, stale)
    with connection() as conn, conn.cursor() as cur:
        cur.execute(f"SELECT count(*) AS n {_AGENT_FROM} WHERE {where}", params)
        return cur.fetchone()["n"]


def active_scopes_by_team(tenant: str) -> list[dict]:
    """Çakışma kontrolü: kiracıdaki aktif ajanların kapsamları."""
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """SELECT a.name, a.owner_team, v.semver, v.manifest_json->'data_scopes' AS scopes
               FROM agent a JOIN agent_version v ON v.agent_id = a.id
               WHERE a.tenant = %s AND v.state = 'active'""",
            (tenant,),
        )
        return cur.fetchall()


def list_tenants() -> list[str]:
    with connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT DISTINCT tenant FROM agent ORDER BY tenant")
        return [row["tenant"] for row in cur.fetchall()]
