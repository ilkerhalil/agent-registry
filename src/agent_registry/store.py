"""SQL erişim katmanı — iş kuralları burada YOK, yalnız veri."""

from typing import Any

from psycopg.types.json import Jsonb

from .db import connection


def _one(cur) -> dict[str, Any] | None:
    return cur.fetchone()


def insert_agent(
    *,
    name: str,
    tenant: str,
    owner_team: str,
    purpose: str,
    criticality: str,
    data_classification: str,
) -> dict:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """INSERT INTO agent
                 (name, tenant, owner_team, purpose, criticality, data_classification)
               VALUES (%s, %s, %s, %s, %s, %s)
               RETURNING id, name, tenant, owner_team, purpose, created_at""",
            (name, tenant, owner_team, purpose, criticality, data_classification),
        )
        row = cur.fetchone()
        return row


def get_agent(tenant: str, name: str) -> dict | None:
    with connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM agent WHERE tenant = %s AND name = %s", (tenant, name))
        return _one(cur)


def retire_agent(tenant: str, name: str) -> dict | None:
    """Ajanı emekliye ayırır; zaten emekliyse None döner (yarış güvenli)."""
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE agent SET retired_at = now() "
            "WHERE tenant = %s AND name = %s AND retired_at IS NULL "
            "RETURNING retired_at",
            (tenant, name),
        )
        return cur.fetchone()


def stop_agent_deployments(agent_id: int) -> None:
    """Ajanın tüm ortamlardaki aktif deployment'larını kapatır."""
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE deployment SET status = 'stopped' WHERE agent_id = %s AND status = 'active'",
            (agent_id,),
        )


def referenced_artifacts() -> set[str]:
    """Herhangi bir sürümün işaret ettiği artefakt anahtarları."""
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT DISTINCT eval_artifact FROM agent_version WHERE eval_artifact IS NOT NULL"
        )
        return {row["eval_artifact"] for row in cur.fetchall()}


def insert_version(
    *,
    agent_id: int,
    semver: str,
    manifest_json: dict,
    manifest_hash: str,
    git_commit: str | None,
    eval_suite: str | None,
    created_by: str,
) -> dict:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """INSERT INTO agent_version
                 (agent_id, semver, manifest_json, manifest_hash, git_commit,
                  eval_suite, created_by)
               VALUES (%s, %s, %s, %s, %s, %s, %s)
               RETURNING id, agent_id, semver, state, manifest_hash, created_at""",
            (
                agent_id,
                semver,
                Jsonb(manifest_json),
                manifest_hash,
                git_commit,
                eval_suite,
                created_by,
            ),
        )
        row = cur.fetchone()
        return row


def get_version(agent_id: int, semver: str) -> dict | None:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT * FROM agent_version WHERE agent_id = %s AND semver = %s",
            (agent_id, semver),
        )
        return _one(cur)


def list_versions(agent_id: int) -> list[dict]:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """SELECT id, semver, state, manifest_json, manifest_hash, eval_result,
                      eval_suite, eval_artifact
                 FROM agent_version
                WHERE agent_id = %s
                ORDER BY created_at, id""",
            (agent_id,),
        )
        return cur.fetchall()


def get_active_version(agent_id: int) -> dict | None:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT * FROM agent_version WHERE agent_id = %s AND state = 'active'",
            (agent_id,),
        )
        return _one(cur)


def set_state(version_id: int, state: str) -> None:
    with connection() as conn, conn.cursor() as cur:
        cur.execute("UPDATE agent_version SET state = %s WHERE id = %s", (state, version_id))


def set_eval_result(
    version_id: int, eval_result: dict, suite: str, artifact: str | None = None
) -> None:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE agent_version "
            "SET eval_result = %s, eval_suite = %s, eval_artifact = COALESCE(%s, eval_artifact) "
            "WHERE id = %s",
            (Jsonb(eval_result), suite, artifact, version_id),
        )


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
) -> dict:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """INSERT INTO promotion
                 (from_version, to_version, gate_results_json, approver, decision,
                  env, region, requested_by, expires_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
               RETURNING id, decision, decided_at""",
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
            ),
        )
        row = cur.fetchone()
        return row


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


def insert_approval(promotion_id: int, actor: str) -> dict | None:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """INSERT INTO promotion_approval (promotion_id, actor)
               VALUES (%s, %s)
               ON CONFLICT (promotion_id, actor) DO NOTHING
               RETURNING id, created_at""",
            (promotion_id, actor),
        )
        return cur.fetchone()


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


def insert_deployment(
    *,
    version_id: int,
    agent_id: int,
    env: str,
    deployed_by: str,
    config_hash: str | None,
    region: str = "default",
    status: str = "active",
    canary_weight: int = 0,
) -> dict:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """INSERT INTO deployment
                 (version_id, agent_id, env, region, config_hash, deployed_by,
                  status, canary_weight)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
               RETURNING id, env, region, status, canary_weight, deployed_at""",
            (
                version_id,
                agent_id,
                env,
                region,
                config_hash,
                deployed_by,
                status,
                canary_weight,
            ),
        )
        row = cur.fetchone()
        return row


def get_active_deployment(agent_id: int, env: str, region: str | None = None) -> dict | None:
    """Bir ajanın belirli ortam (ve varsa bölge) içindeki aktif sürümü."""
    region_filter = " AND d.region = %s" if region else ""
    params: list[Any] = [agent_id, env]
    if region:
        params.append(region)
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            f"""SELECT v.*, d.region, d.canary_weight
                  FROM deployment d
                  JOIN agent_version v ON v.id = d.version_id
                 WHERE d.agent_id = %s AND d.env = %s AND d.status = 'active'
                   AND v.state NOT IN ('retired', 'blocked'){region_filter}
                 ORDER BY d.deployed_at DESC
                 LIMIT 1""",
            params,
        )
        return _one(cur)


def get_canary_deployment(agent_id: int, env: str, region: str) -> dict | None:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """SELECT v.*, d.region, d.canary_weight
                 FROM deployment d
                 JOIN agent_version v ON v.id = d.version_id
                WHERE d.agent_id = %s AND d.env = %s AND d.region = %s
                  AND d.status = 'canary'
                  AND v.state NOT IN ('retired', 'blocked')
                ORDER BY d.deployed_at DESC
                LIMIT 1""",
            (agent_id, env, region),
        )
        return _one(cur)


def stop_env_deployments(agent_id: int, env: str, region: str | None = None) -> None:
    """Aynı ortam (ve varsa bölge) içindeki aktif + canary deployment'ları kapatır."""
    region_filter = " AND region = %s" if region else ""
    params: list[Any] = [agent_id, env]
    if region:
        params.append(region)
    with connection() as conn, conn.cursor() as cur:
        sql = (
            "UPDATE deployment SET status = 'stopped' "
            "WHERE agent_id = %s AND env = %s AND status IN ('active', 'canary')" + region_filter
        )
        cur.execute(sql, params)


def stop_canary_deployments(agent_id: int, env: str, region: str) -> None:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """UPDATE deployment SET status = 'stopped'
                WHERE agent_id = %s AND env = %s AND region = %s AND status = 'canary'""",
            (agent_id, env, region),
        )


def stop_deployments(version_id: int) -> None:
    """Bir sürümün tüm ortamlardaki deployment'larını kapatır."""
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE deployment SET status = 'stopped' "
            "WHERE version_id = %s AND status IN ('active', 'canary')",
            (version_id,),
        )


def insert_attestation(
    *,
    agent_id: int,
    version_id: int,
    tenant: str,
    env: str,
    region: str,
    manifest_hash: str,
    run_id: str,
    reported_by: str,
) -> dict | None:
    """run_id tekildir; aynı çalıştırma tekrar bildirilirse None döner."""
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """INSERT INTO runtime_attestation
                 (agent_id, version_id, tenant, env, region, manifest_hash, run_id, reported_by)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (run_id) DO NOTHING
               RETURNING id, reported_at""",
            (agent_id, version_id, tenant, env, region, manifest_hash, run_id, reported_by),
        )
        return cur.fetchone()


def coverage_snapshot(tenant: str | None = None, hours: int = 24) -> dict:
    """Son `hours` saatte attest edilen aktif deployment oranı."""
    tenant_filter = " AND a.tenant = %s" if tenant else ""
    params: list[Any] = [tenant] if tenant else []
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            f"""SELECT count(*) AS n
                  FROM deployment d JOIN agent a ON a.id = d.agent_id
                 WHERE d.status = 'active' AND a.retired_at IS NULL{tenant_filter}""",
            params,
        )
        active = cur.fetchone()["n"]

        cur.execute(
            f"""SELECT count(*) AS total,
                       count(DISTINCT (r.agent_id, r.env)) AS covered
                  FROM runtime_attestation r JOIN agent a ON a.id = r.agent_id
                 WHERE r.reported_at > now() - (%s * interval '1 hour'){tenant_filter}""",
            [hours, *params],
        )
        row = cur.fetchone()

    covered = row["covered"] or 0
    return {
        "active_deployments": active,
        "attested_deployments": covered,
        "attestations": row["total"] or 0,
        "coverage_ratio": (covered / active) if active else 0.0,
    }


def resolve_counts(tenant: str | None = None) -> dict[str, int]:
    """Audit'teki `version.resolve` olaylarını ortama göre sayar."""
    sql = (
        "SELECT detail->>'env' AS env, count(*) AS n FROM audit_event "
        "WHERE action = 'version.resolve' AND detail ? 'env'"
    )
    params: list[Any] = []
    if tenant:
        sql += " AND detail->>'tenant' = %s"
        params.append(tenant)
    sql += " GROUP BY 1"
    with connection() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return {row["env"]: row["n"] for row in cur.fetchall()}


def insert_dependencies(version_id: int, deps: list[tuple[str, str]]) -> None:
    if not deps:
        return
    with connection() as conn, conn.cursor() as cur:
        cur.executemany(
            """INSERT INTO dependency (version_id, kind, ref)
               VALUES (%s, %s, %s) ON CONFLICT DO NOTHING""",
            [(version_id, kind, ref) for kind, ref in deps],
        )


def insert_audit(
    *,
    actor: str,
    action: str,
    object_type: str,
    object_id: str,
    before_hash: str | None = None,
    after_hash: str | None = None,
    detail: dict | None = None,
    source_ip: str | None = None,
) -> None:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """INSERT INTO audit_event
                 (actor, action, object_type, object_id, before_hash, after_hash, detail, source_ip)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
            (
                actor,
                action,
                object_type,
                object_id,
                before_hash,
                after_hash,
                Jsonb(detail) if detail is not None else None,
                source_ip,
            ),
        )


_AGENT_FROM = """FROM agent a
                 LEFT JOIN agent_version v ON v.agent_id = a.id AND v.state = 'active'"""


def _agent_filters(
    tenant: str | None, owner: str | None, stale: bool | None
) -> tuple[str, list[Any]]:
    clauses = ["1 = 1"]
    params: list[Any] = []
    if tenant:
        clauses.append("a.tenant = %s")
        params.append(tenant)
    if owner:
        clauses.append("a.owner_team = %s")
        params.append(owner)
    if stale is True:
        clauses.append("(v.id IS NOT NULL AND v.state_changed_at < now() - interval '90 days')")
    elif stale is False:
        clauses.append("(v.id IS NULL OR v.state_changed_at >= now() - interval '90 days')")
    return " AND ".join(clauses), params


def list_agents(
    tenant: str | None = None,
    owner: str | None = None,
    stale: bool | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[dict]:
    where, params = _agent_filters(tenant, owner, stale)
    sql = f"""SELECT a.id, a.name, a.tenant, a.owner_team, a.purpose, a.retired_at,
                     v.semver AS active_version, v.created_at AS active_since
              {_AGENT_FROM}
              WHERE {where}
              ORDER BY a.tenant, a.name
              LIMIT %s OFFSET %s"""
    with connection() as conn, conn.cursor() as cur:
        cur.execute(sql, [*params, limit, offset])
        return cur.fetchall()


def count_agents(
    tenant: str | None = None, owner: str | None = None, stale: bool | None = None
) -> int:
    where, params = _agent_filters(tenant, owner, stale)
    with connection() as conn, conn.cursor() as cur:
        cur.execute(f"SELECT count(*) AS n {_AGENT_FROM} WHERE {where}", params)
        return cur.fetchone()["n"]


def active_scopes_by_team(tenant: str) -> list[dict]:
    """Çakışma kontrolü: kiracıdaki aktif ajanların kapsamları."""
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            """SELECT a.name, a.owner_team, v.semver, v.manifest_json->'data_scopes' AS scopes
               FROM agent a JOIN agent_version v ON v.agent_id = a.id
               WHERE a.tenant = %s AND v.state = 'active'""",
            (tenant,),
        )
        return cur.fetchall()


# ------------------------------------------------------------------ kataloglar (M2)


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


def list_tenants() -> list[str]:
    with connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT DISTINCT tenant FROM agent ORDER BY tenant")
        return [row["tenant"] for row in cur.fetchall()]


def metrics_snapshot(tenant: str | None = None) -> dict:
    """Prometheus için sayaçlar: ajan, sürüm durumu, deployment, bayat sürüm."""
    where = " WHERE a.tenant = %s" if tenant else ""
    params: list[Any] = [tenant] if tenant else []
    with connection() as conn, conn.cursor() as cur:
        cur.execute(f"SELECT count(*) AS n FROM agent a{where}", params)
        agents = cur.fetchone()["n"]

        cur.execute(
            f"""SELECT v.state, count(*) AS n
                FROM agent_version v JOIN agent a ON a.id = v.agent_id{where}
                GROUP BY v.state""",
            params,
        )
        versions = {row["state"]: row["n"] for row in cur.fetchall()}

        cur.execute(
            f"""SELECT d.env, count(*) AS n
                FROM deployment d JOIN agent a ON a.id = d.agent_id
                WHERE d.status = 'active'{(" AND a.tenant = %s") if tenant else ""}
                GROUP BY d.env""",
            params,
        )
        deployments = {row["env"]: row["n"] for row in cur.fetchall()}

        cur.execute(
            f"""SELECT count(*) AS n FROM agent_version v JOIN agent a ON a.id = v.agent_id
                WHERE v.state = 'active' AND v.state_changed_at < now() - interval '90 days'
                {(" AND a.tenant = %s") if tenant else ""}""",
            params,
        )
        stale = cur.fetchone()["n"]

        cur.execute(
            f"""SELECT count(*) AS n FROM agent_version v JOIN agent a ON a.id = v.agent_id
                WHERE v.state = 'blocked'{(" AND a.tenant = %s") if tenant else ""}""",
            params,
        )
        blocked = cur.fetchone()["n"]

    return {
        "agents": agents,
        "versions": versions,
        "deployments": deployments,
        "stale_active": stale,
        "blocked": blocked,
    }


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


def audit_export(
    tenant: str | None = None,
    since=None,
    until=None,
    limit: int = 10_000,
) -> list[dict]:
    """Uyum dışa aktarımı: tenant, olayın detail'inden veya object_id önekinden."""
    sql = "SELECT * FROM audit_event WHERE 1 = 1"
    params: list[Any] = []
    if tenant and tenant != "*":
        sql += " AND (detail->>'tenant' = %s OR split_part(object_id, '/', 1) = %s)"
        params.extend([tenant, tenant])
    if since is not None:
        sql += " AND ts >= %s"
        params.append(since)
    if until is not None:
        sql += " AND ts <= %s"
        params.append(until)
    sql += " ORDER BY id LIMIT %s"
    params.append(limit)
    with connection() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def report_snapshot(tenant: str | None = None) -> dict:
    """Operasyon raporu: durum dağılımı, kapsama, sahipsiz/bayat ajanlar."""
    metrics = metrics_snapshot(tenant)
    coverage = coverage_snapshot(tenant)
    tenant_filter = " AND a.tenant = %s" if tenant else ""
    params: list[Any] = [tenant] if tenant else []
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            f"""SELECT count(*) AS n
                  FROM agent a
                  LEFT JOIN agent_version v ON v.agent_id = a.id AND v.state = 'active'
                 WHERE v.id IS NULL{tenant_filter}""",
            params,
        )
        no_active = cur.fetchone()["n"]
        cur.execute(
            f"""SELECT count(*) AS n
                  FROM agent a
                  LEFT JOIN team_catalog t
                    ON t.name = a.owner_team AND (t.tenant = '*' OR t.tenant = a.tenant)
                 WHERE t.name IS NULL{tenant_filter}""",
            params,
        )
        unowned = cur.fetchone()["n"]
    return {**metrics, "coverage": coverage, "orphan_no_active": no_active, "unowned": unowned}


def audit_events_before(before, limit: int = 10_000) -> list[dict]:
    """Arşivleme için verilen zamandan önceki olaylar; kayıtlar silinmez."""
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT * FROM audit_event WHERE ts < %s ORDER BY id LIMIT %s",
            (before, limit),
        )
        return cur.fetchall()


def audit_events(
    object_type: str | None = None,
    object_id: str | None = None,
    limit: int = 100,
    before_id: int | None = None,
    since=None,
    until=None,
) -> list[dict]:
    sql = "SELECT * FROM audit_event WHERE 1 = 1"
    params: list[Any] = []
    if object_type:
        sql += " AND object_type = %s"
        params.append(object_type)
    if object_id:
        sql += " AND object_id = %s"
        params.append(object_id)
    if before_id is not None:
        sql += " AND id < %s"
        params.append(before_id)
    if since is not None:
        sql += " AND ts >= %s"
        params.append(since)
    if until is not None:
        sql += " AND ts <= %s"
        params.append(until)
    sql += " ORDER BY id DESC LIMIT %s"
    params.append(limit)
    with connection() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()
