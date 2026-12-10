"""Karar kayıtları: reddin nedenini sonradan okumak için append-only tanılama izi."""

from typing import Any

from psycopg.types.json import Jsonb

from ..db import connection


def insert_decision(
    *,
    decision_id: str,
    actor: str,
    tenant: str | None,
    method: str,
    path: str,
    status: int,
    code: str,
    message: str,
    detail: dict | None = None,
    request_id: str | None = None,
    source_ip: str | None = None,
) -> None:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """INSERT INTO decision
                 (id, actor, tenant, method, path, status, code, message, detail,
                  request_id, source_ip)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (id) DO NOTHING""",
            (
                decision_id,
                actor,
                tenant,
                method,
                path,
                status,
                code,
                message,
                Jsonb(detail) if detail is not None else None,
                request_id,
                source_ip,
            ),
        )


def get_decision(decision_id: str) -> dict | None:
    with connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM decision WHERE id = %s", (decision_id,))
        return cur.fetchone()


def recent_decisions(*, tenant: str | None = None, limit: int = 50) -> list[dict]:
    sql = "SELECT * FROM decision WHERE 1 = 1"
    params: list[Any] = []
    if tenant:
        sql += " AND tenant = %s"
        params.append(tenant)
    sql += " ORDER BY ts DESC, id DESC LIMIT %s"
    params.append(min(limit, 200))
    with connection() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def prune_decisions(*, keep_days: int = 90) -> int:
    """Saklama süresini geçen tanılama kayıtlarını siler; audit defterine dokunmaz."""
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            "DELETE FROM decision WHERE ts < now() - make_interval(days => %s)",
            (keep_days,),
        )
        return cur.rowcount
