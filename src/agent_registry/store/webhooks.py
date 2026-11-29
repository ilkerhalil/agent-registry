"""Webhook abonelikleri ve outbox teslimatları."""

from psycopg.types.json import Jsonb

from ..db import connection


def upsert_webhook(
    *,
    tenant: str,
    name: str,
    url: str,
    secret_enc: str,
    events: list[str],
    active: bool = True,
) -> dict:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """INSERT INTO webhook (tenant, name, url, secret, secret_enc, events, active)
               VALUES (%s, %s, %s, '', %s, %s, %s)
               ON CONFLICT (tenant, name) DO UPDATE
                 SET url = EXCLUDED.url, secret = '',
                     secret_enc = EXCLUDED.secret_enc,
                     events = EXCLUDED.events, active = EXCLUDED.active
               RETURNING id, tenant, name, url, events, active, created_at""",
            (tenant, name, url, secret_enc, Jsonb(events), active),
        )
        return cur.fetchone()


def list_webhooks(tenant: str | None = None) -> list[dict]:
    if tenant and tenant != "*":
        sql = (
            "SELECT id, tenant, name, url, events, active, created_at FROM webhook "
            "WHERE tenant IN ('*', %s) ORDER BY tenant, name"
        )
        params: tuple = (tenant,)
    else:
        sql = (
            "SELECT id, tenant, name, url, events, active, created_at FROM webhook "
            "WHERE tenant = '*' ORDER BY name"
        )
        params = ()
    with connection() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def due_webhook_deliveries(limit: int = 50) -> list[dict]:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """SELECT d.id AS delivery_id, d.attempts,
                      w.id AS webhook_id, w.url,
                      COALESCE(NULLIF(w.secret_enc, ''), w.secret) AS secret,
                      e.id AS event_id, e.action, e.object_type, e.object_id,
                      e.actor, e.ts, e.detail
                 FROM webhook_delivery d
                 JOIN webhook w ON w.id = d.webhook_id
                 JOIN audit_event e ON e.id = d.event_id
                WHERE d.status IN ('pending', 'failed')
                  AND d.next_attempt_at <= now()
                  AND w.active
                ORDER BY d.id
                LIMIT %s""",
            (limit,),
        )
        return cur.fetchall()


def mark_delivery_delivered(delivery_id: int) -> None:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """UPDATE webhook_delivery
                  SET status = 'delivered', attempts = attempts + 1,
                      delivered_at = now(), last_error = NULL
                WHERE id = %s""",
            (delivery_id,),
        )


def mark_delivery_failed(
    delivery_id: int, error: str, retry_seconds: int, max_attempts: int
) -> None:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """UPDATE webhook_delivery
                  SET status = 'failed',
                      attempts = attempts + 1,
                      last_error = %s,
                      next_attempt_at = CASE
                          WHEN attempts + 1 >= %s THEN now() + interval '1 year'
                          ELSE now() + (%s * interval '1 second')
                      END
                WHERE id = %s""",
            (error, max_attempts, retry_seconds, delivery_id),
        )
