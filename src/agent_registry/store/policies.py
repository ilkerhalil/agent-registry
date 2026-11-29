"""Policy-as-code kayıtları."""

from psycopg.types.json import Jsonb

from ..db import connection


def insert_policy(*, tenant: str, name: str, rules: dict, digest: str, created_by: str) -> dict:
    """Yeni politika sürümü ekler ve aynı adlı önceki aktif sürümü kapatır."""
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE policy SET active = FALSE WHERE tenant = %s AND name = %s AND active",
            (tenant, name),
        )
        cur.execute(
            "SELECT COALESCE(max(version), 0) + 1 AS v FROM policy WHERE tenant = %s AND name = %s",
            (tenant, name),
        )
        version = cur.fetchone()["v"]
        cur.execute(
            """INSERT INTO policy (tenant, name, version, rules, hash, created_by)
               VALUES (%s, %s, %s, %s, %s, %s)
               RETURNING id, tenant, name, version, hash, active, created_at""",
            (tenant, name, version, Jsonb(rules), digest, created_by),
        )
        return cur.fetchone()


def list_policies(tenant: str | None = None) -> list[dict]:
    """Aktif politikalar: kiracıya özel + global."""
    if tenant and tenant != "*":
        sql = "SELECT * FROM policy WHERE tenant IN ('*', %s) AND active ORDER BY tenant, name"
        params: tuple = (tenant,)
    else:
        sql = "SELECT * FROM policy WHERE tenant = '*' AND active ORDER BY name"
        params = ()
    with connection() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()
