"""Runtime human approvals stored in the registry (single-use, bound to trace/tool/args)."""

from datetime import UTC, datetime, timedelta

from ..db import connection


def create(
    *,
    tenant: str,
    trace_id: str,
    tool: str,
    args_digest: str,
    requested_by: str,
    ttl_seconds: int,
) -> dict:
    expires_at = datetime.now(UTC) + timedelta(seconds=ttl_seconds)
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """INSERT INTO runtime_approval
                 (tenant, trace_id, tool, args_digest, requested_by, expires_at)
               VALUES (%s, %s, %s, %s, %s, %s)
               RETURNING *""",
            (tenant, trace_id, tool, args_digest, requested_by, expires_at),
        )
        return cur.fetchone()


def get(approval_id: int) -> dict | None:
    with connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM runtime_approval WHERE id = %s", (approval_id,))
        return cur.fetchone()


def decide(*, approval_id: int, actor: str, decision: str, reason: str | None) -> dict | None:
    state = "approved" if decision == "approve" else "denied"
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """UPDATE runtime_approval
                  SET state=%s, decided_by=%s, decided_at=now(), decision_reason=%s
                WHERE id=%s AND state='pending' AND expires_at > now()
                RETURNING *""",
            (state, actor, reason, approval_id),
        )
        return cur.fetchone()


def consume(
    *, approval_id: int, tenant: str, trace_id: str, tool: str, args_digest: str
) -> dict | None:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """UPDATE runtime_approval
                  SET state='consumed', consumed_at=now()
                WHERE id=%s AND state='approved' AND expires_at > now()
                  AND tenant=%s AND trace_id=%s AND tool=%s AND args_digest=%s
                RETURNING *""",
            (approval_id, tenant, trace_id, tool, args_digest),
        )
        return cur.fetchone()
