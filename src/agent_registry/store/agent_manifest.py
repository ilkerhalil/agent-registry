"""Agent Manifest ihraç kaydı: imzalanan belge silinmese de, kim ne zaman imzaladı bilinsin."""

from __future__ import annotations

import json
from typing import Any

from ..db import connection


def insert_agent_manifest(
    *,
    tenant: str,
    agent: str,
    version: str,
    manifest_id: str,
    manifest_hash: str,
    key_id: str,
    payload: dict[str, Any],
    cose: bytes,
    actor: str,
) -> dict[str, Any]:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """INSERT INTO agent_manifest_export
                   (tenant, agent, version, manifest_id, manifest_hash, key_id,
                    payload, cose, actor)
               VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s)
               RETURNING id, tenant, agent, version, manifest_id, manifest_hash, key_id,
                         actor, created_at""",
            (
                tenant,
                agent,
                version,
                manifest_id,
                manifest_hash,
                key_id,
                json.dumps(payload),
                cose,
                actor,
            ),
        )
        return cur.fetchone()


def list_agent_manifests(
    tenant: str, agent: str, version: str, limit: int = 20
) -> list[dict[str, Any]]:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """SELECT id, manifest_id, manifest_hash, key_id, actor, created_at
                 FROM agent_manifest_export
                WHERE tenant = %s AND agent = %s AND version = %s
                ORDER BY created_at DESC
                LIMIT %s""",
            (tenant, agent, version, limit),
        )
        return cur.fetchall()


def get_agent_manifest(manifest_id: str) -> dict[str, Any] | None:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """SELECT id, tenant, agent, version, manifest_id, manifest_hash, key_id,
                      payload, actor, created_at
                 FROM agent_manifest_export
                WHERE manifest_id = %s
                ORDER BY created_at DESC
                LIMIT 1""",
            (manifest_id,),
        )
        return cur.fetchone()
