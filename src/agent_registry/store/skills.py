"""Beceri kataloğu: ad, sahip, açıklama ve istediği kapsamlar.

Araç kataloğundan farkı: bir becerinin şeması ya da sunucusu yok — bir istem ve bir araç
zinciri var. Yine de onaylanması ve sahibinin olması gerekir, çünkü kapıda düşen şey
"katalogda yok" ya da "ilan edilmemiş kapsam" olur.
"""

from __future__ import annotations

from ..db import connection


def upsert_skill(
    tenant: str,
    name: str,
    owner: str,
    *,
    description: str = "",
    required_scopes: list[str] | None = None,
    approved_by: str | None = None,
) -> dict:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """INSERT INTO skill_catalog
                   (tenant, name, owner, description, required_scopes, approved_by)
               VALUES (%s, %s, %s, %s, %s, %s)
               ON CONFLICT (tenant, name) DO UPDATE
                 SET owner = EXCLUDED.owner,
                     description = EXCLUDED.description,
                     required_scopes = EXCLUDED.required_scopes,
                     approved_by = EXCLUDED.approved_by,
                     approved_at = now()
               RETURNING id, tenant, name, owner, description, required_scopes,
                         approved_by, approved_at""",
            (tenant, name, owner, description, required_scopes or [], approved_by),
        )
        return cur.fetchone()


def get_skill(tenant: str, name: str) -> dict | None:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT id, tenant, name, owner, description, required_scopes, "
            "approved_by, approved_at "
            "FROM skill_catalog WHERE name = %s AND tenant IN ('*', %s) "
            "ORDER BY (tenant = %s) DESC LIMIT 1",
            (name, tenant, tenant),
        )
        return cur.fetchone()


def list_skills(tenant: str | None = None) -> list[dict]:
    """Kiracı + global beceriler; her biri için onu ilan eden sürüm sayısı."""
    sql = """SELECT s.name, s.tenant, s.owner, s.description, s.required_scopes,
                    s.approved_by, s.approved_at,
                    (SELECT count(*) FROM agent_version v
                            JOIN agent a ON a.id = v.agent_id
                      WHERE jsonb_exists(v.manifest_json->'skills', s.name)) AS agents
               FROM skill_catalog s
              WHERE s.tenant IN ('*', %s)
              ORDER BY s.name"""
    with connection() as conn, conn.cursor() as cur:
        cur.execute(sql, (tenant or "*",))
        return cur.fetchall()


def delete_skill(tenant: str, name: str) -> bool:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            "DELETE FROM skill_catalog WHERE name = %s AND tenant = %s",
            (name, tenant),
        )
        return cur.rowcount > 0


def agents_using_skill(name: str, tenant: str) -> list[dict]:
    """Beceriyi ilan eden sürümler: kimin sözleşmesinde duruyor."""
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT a.name AS agent, a.tenant, v.semver, v.state "
            "FROM agent_version v JOIN agent a ON a.id = v.agent_id "
            "WHERE jsonb_exists(v.manifest_json->'skills', %s) AND a.tenant IN ('*', %s) "
            "ORDER BY a.name, v.semver",
            (name, tenant),
        )
        return cur.fetchall()
