"""Terfi kayıtları ve onaylar."""

from psycopg.types.json import Jsonb

from ..db import connection


def insert_promotion(
    *,
    from_version: int | None,
    to_version: int,
    gate_results: dict,
    approver: str,
    decision: str,
    env: str = "prod",
    region: str = "default",
    requested_by: str | None = None,
    expires_at=None,
    policy_hash: str | None = None,
) -> dict:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """INSERT INTO promotion
                 (from_version, to_version, gate_results_json, approver, decision,
                  env, region, requested_by, expires_at, policy_hash)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               RETURNING id, decision, decided_at, policy_hash""",
            (
                from_version,
                to_version,
                Jsonb(gate_results),
                approver,
                decision,
                env,
                region,
                requested_by,
                expires_at,
                policy_hash,
            ),
        )
        return cur.fetchone()


def list_promotions(agent_id: int, limit: int = 50) -> list[dict]:
    """Terfi geçmişi: kim istedi, kim onayladı, hangi politika altında."""
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """SELECT p.id, p.env, p.region, p.decision, p.approver, p.requested_by,
                      p.decided_at, p.expires_at, p.policy_hash, v.semver,
                      (SELECT count(*) FROM promotion_approval pa
                        WHERE pa.promotion_id = p.id) AS approvals
                 FROM promotion p
                 JOIN agent_version v ON v.id = p.to_version
                WHERE v.agent_id = %s
                ORDER BY p.id DESC
                LIMIT %s""",
            (agent_id, limit),
        )
        return cur.fetchall()


def get_promotion_context(promotion_id: int) -> dict | None:
    """Pending terfi için kilitli bağlam: tenant, ajan, sürüm, ortam."""
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """SELECT p.*, v.semver, v.manifest_hash, a.tenant, a.name
                 FROM promotion p
                 JOIN agent_version v ON v.id = p.to_version
                 JOIN agent a ON a.id = v.agent_id
                WHERE p.id = %s
                FOR UPDATE OF p""",
            (promotion_id,),
        )
        return cur.fetchone()


def insert_approval(promotion_id: int, actor: str, roles: list[str] | None = None) -> dict | None:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """INSERT INTO promotion_approval (promotion_id, actor, approver_roles)
               VALUES (%s, %s, %s)
               ON CONFLICT (promotion_id, actor) DO NOTHING
               RETURNING id, created_at""",
            (promotion_id, actor, list(roles or [])),
        )
        return cur.fetchone()


def approval_roles(promotion_id: int) -> set[str]:
    """Onaylarda görülen roller (rol etiketli onay denetimi için)."""
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """SELECT DISTINCT unnest(approver_roles) AS role
                 FROM promotion_approval
                WHERE promotion_id = %s""",
            (promotion_id,),
        )
        return {row["role"] for row in cur.fetchall() if row["role"]}


def count_approvals(promotion_id: int) -> int:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT count(*) AS n FROM promotion_approval WHERE promotion_id = %s",
            (promotion_id,),
        )
        return cur.fetchone()["n"]


def set_promotion_decision(promotion_id: int, decision: str) -> None:
    with connection() as conn, conn.cursor() as cur:
        cur.execute("UPDATE promotion SET decision = %s WHERE id = %s", (decision, promotion_id))


def expire_pending_promotions() -> list[int]:
    """Süresi dolmuş pending terfileri reddeder; etkilenen id'leri döner."""
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """UPDATE promotion SET decision = 'rejected'
                WHERE decision = 'pending'
                  AND expires_at IS NOT NULL
                  AND expires_at <= now()
                RETURNING id"""
        )
        return [row["id"] for row in cur.fetchall()]
