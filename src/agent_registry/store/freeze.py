"""Dondurma (freeze) kayıtları: append-only olaylar, türetilmiş durum görünümü."""

from typing import Any

from ..db import connection


def record_revocation(
    *, tenant: str, name: str, frozen: bool, reason: str | None, actor: str
) -> dict:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """INSERT INTO revocation_event (tenant, name, frozen, reason, actor)
               VALUES (%s, %s, %s, %s, %s)
               RETURNING *""",
            (tenant, name, frozen, reason, actor),
        )
        row = cur.fetchone()
    assert row is not None
    return row


def freeze_state(*, tenant: str, name: str) -> dict | None:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT * FROM agent_freeze_state WHERE tenant = %s AND name = %s",
            (tenant, name),
        )
        return cur.fetchone()


def active_freezes(*, tenant: str | None = None) -> list[dict]:
    sql = "SELECT * FROM agent_freeze_state WHERE frozen = true"
    params: list[Any] = []
    if tenant:
        sql += " AND tenant = %s"
        params.append(tenant)
    sql += " ORDER BY tenant, name"
    with connection() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def revocations_since(cursor: int, limit: int = 500) -> list[dict]:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """SELECT * FROM revocation_event WHERE id > %s ORDER BY id LIMIT %s""",
            (cursor, min(limit, 1000)),
        )
        return cur.fetchall()


def max_revocation_id() -> int:
    with connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT COALESCE(MAX(id), 0) AS cursor FROM revocation_event")
        row = cur.fetchone()
    return int(row["cursor"]) if row else 0
