"""Araç, model ve ekip katalogları + etki analizi."""

from typing import Any

from psycopg.types.json import Jsonb

from ..db import connection


def upsert_tool(tenant: str, name: str, owner: str, description: str = "") -> None:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """INSERT INTO tool_catalog (tenant, name, owner, description)
               VALUES (%s, %s, %s, %s)
               ON CONFLICT (tenant, name) DO UPDATE
                 SET owner = EXCLUDED.owner, description = EXCLUDED.description""",
            (tenant, name, owner, description),
        )


def list_tools(tenant: str | None = None) -> list[dict]:
    """Kiracıya özel + global araçlar; aynı adda kiracı kaydı globali gölgeler."""
    if tenant and tenant != "*":
        sql = """SELECT DISTINCT ON (name) name, owner, description, tenant
                   FROM tool_catalog
                  WHERE tenant IN ('*', %s)
                  ORDER BY name, (tenant = %s) DESC"""
        params: tuple = (tenant, tenant)
    else:
        sql = (
            "SELECT name, owner, description, tenant FROM tool_catalog "
            "WHERE tenant = '*' ORDER BY name"
        )
        params = ()
    with connection() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def upsert_model(tenant: str, name: str, provider: str, note: str = "") -> None:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """INSERT INTO model_catalog (tenant, name, provider, note)
               VALUES (%s, %s, %s, %s)
               ON CONFLICT (tenant, name) DO UPDATE
                 SET provider = EXCLUDED.provider, note = EXCLUDED.note""",
            (tenant, name, provider, note),
        )


def list_models(tenant: str | None = None) -> list[dict]:
    if tenant and tenant != "*":
        sql = """SELECT DISTINCT ON (name) name, provider, note, tenant
                   FROM model_catalog
                  WHERE tenant IN ('*', %s)
                  ORDER BY name, (tenant = %s) DESC"""
        params: tuple = (tenant, tenant)
    else:
        sql = (
            "SELECT name, provider, note, tenant FROM model_catalog "
            "WHERE tenant = '*' ORDER BY name"
        )
        params = ()
    with connection() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def upsert_team(tenant: str, name: str, on_call: str, allowed_scopes: list[str]) -> None:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """INSERT INTO team_catalog (tenant, name, on_call, allowed_scopes)
               VALUES (%s, %s, %s, %s)
               ON CONFLICT (tenant, name) DO UPDATE
                 SET on_call = EXCLUDED.on_call, allowed_scopes = EXCLUDED.allowed_scopes""",
            (tenant, name, on_call, Jsonb(allowed_scopes)),
        )


def list_teams(tenant: str | None = None) -> dict[str, dict]:
    if tenant and tenant != "*":
        sql = """SELECT DISTINCT ON (name) name, on_call, allowed_scopes, tenant
                   FROM team_catalog
                  WHERE tenant IN ('*', %s)
                  ORDER BY name, (tenant = %s) DESC"""
        params: tuple = (tenant, tenant)
    else:
        sql = (
            "SELECT name, on_call, allowed_scopes, tenant FROM team_catalog "
            "WHERE tenant = '*' ORDER BY name"
        )
        params = ()
    with connection() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return {row["name"]: row for row in cur.fetchall()}


def agent_versions_using(kind: str, value: str, tenant: str | None = None) -> list[dict]:
    """Etki analizi: verilen aracı/modeli aktif sürümünde kullanan ajanlar."""
    if kind == "tools":
        condition = "jsonb_exists(v.manifest_json->'tools', %s)"
    elif kind == "models":
        condition = (
            "(v.manifest_json->'model_policy'->>'primary' = %s "
            "OR v.manifest_json->'model_policy'->>'escalate_to' = %s)"
        )
    else:
        raise ValueError(f"bilinmeyen katalog türü: {kind}")
    filters = ["v.state = 'active'", condition]
    params: list[Any] = [value, value] if kind == "models" else [value]
    if tenant and tenant != "*":
        filters.append("a.tenant = %s")
        params.append(tenant)
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            f"""SELECT a.tenant, a.name, a.owner_team, v.semver
                FROM agent_version v JOIN agent a ON a.id = v.agent_id
                WHERE {" AND ".join(filters)}
                ORDER BY a.tenant, a.name""",
            params,
        )
        return cur.fetchall()
