"""MCP sunucu kaydı: taşıma, uç, parmak izi ve onay durumu."""

from __future__ import annotations

from ..db import connection


def upsert_server(
    tenant: str,
    name: str,
    transport: str,
    endpoint: str,
    *,
    fingerprint: str | None = None,
    approved_by: str | None = None,
) -> dict:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """INSERT INTO mcp_server
                   (tenant, name, transport, endpoint, fingerprint, status, approved_by)
               VALUES (%s, %s, %s, %s, %s, 'approved', %s)
               ON CONFLICT (tenant, name) DO UPDATE
                 SET transport = EXCLUDED.transport,
                     endpoint = EXCLUDED.endpoint,
                     fingerprint = COALESCE(EXCLUDED.fingerprint, mcp_server.fingerprint),
                     status = 'approved',
                     approved_by = EXCLUDED.approved_by,
                     approved_at = now()
               RETURNING id, tenant, name, transport, endpoint, fingerprint, status,
                         approved_by, approved_at""",
            (tenant, name, transport, endpoint, fingerprint, approved_by),
        )
        return cur.fetchone()


def revoke_server(tenant: str, name: str) -> bool:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE mcp_server SET status = 'revoked' WHERE tenant = %s AND name = %s",
            (tenant, name),
        )
        return cur.rowcount > 0


def get_server(tenant: str, name: str) -> dict | None:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT name, tenant, transport, endpoint, fingerprint, status, "
            "approved_by, approved_at "
            "FROM mcp_server WHERE name = %s AND tenant IN ('*', %s) "
            "ORDER BY (tenant = %s) DESC LIMIT 1",
            (name, tenant, tenant),
        )
        return cur.fetchone()


def list_servers(tenant: str | None = None) -> list[dict]:
    """Kiracı + global sunucular; her biri için kayıtlı araç sayısı."""
    sql = """SELECT s.name, s.tenant, s.transport, s.endpoint, s.fingerprint, s.status,
                    s.approved_by, s.approved_at,
                    (SELECT count(*) FROM tool_catalog t
                      WHERE t.server = s.name AND t.tenant IN ('*', s.tenant)) AS tools
               FROM mcp_server s
              WHERE s.tenant IN ('*', %s)
              ORDER BY s.name"""
    with connection() as conn, conn.cursor() as cur:
        cur.execute(sql, (tenant or "*",))
        return cur.fetchall()


def tools_of_server(tenant: str, name: str) -> list[dict]:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT name, owner, tenant, schema_hash FROM tool_catalog "
            "WHERE server = %s AND tenant IN ('*', %s) ORDER BY name",
            (name, tenant),
        )
        return cur.fetchall()
