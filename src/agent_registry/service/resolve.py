"""İmzalı çözümleme ve çalışma zamanı attestation'ı."""

import hashlib
import json
from datetime import UTC, datetime, timedelta

from .. import store
from ..config import get_settings
from ..db import transaction
from ..grants import issue_grant
from ..signers import get_grant_signer, get_signer
from .common import RegistryError


def build_signed_payload(
    *,
    agent: str,
    tenant: str,
    version: str,
    env: str,
    manifest_hash: str,
    expires_at: str,
    region: str | None = None,
) -> str:
    """resolve yanıtının imzalanan gövdesi — runtime da aynı biçimi doğrular."""
    payload = {
        "agent": agent,
        "tenant": tenant,
        "version": version,
        "env": env,
        "manifest_hash": manifest_hash,
        "expires_at": expires_at,
    }
    if region is not None:
        payload["region"] = region
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


def _pick_canary(
    routing_key: str, tenant: str, name: str, env: str, region: str, weight: int
) -> bool:
    if weight <= 0:
        return False
    digest = hashlib.sha256(f"{routing_key}:{tenant}:{name}:{env}:{region}".encode()).hexdigest()
    return int(digest, 16) % 100 < weight


def resolve(
    *,
    tenant: str,
    name: str,
    env: str = "prod",
    region: str = "default",
    routing_key: str | None = None,
    actor: str = "runtime",
    source_ip: str | None = None,
) -> dict:
    agent = store.get_agent(tenant, name)
    if not agent:
        raise RegistryError(
            f"{tenant}/{name} is not registered", status=404, code="agent_not_found"
        )
    if agent["retired_at"]:
        raise RegistryError(f"{tenant}/{name} is retired", status=404, code="agent_retired")

    settings = get_settings()
    active = store.get_active_deployment(agent["id"], env, region)
    canary = store.get_canary_deployment(agent["id"], env, region)
    fallback = False
    if not active and not canary and settings.region_fallback and region != "default":
        active = store.get_active_deployment(agent["id"], env, "default")
        canary = store.get_canary_deployment(agent["id"], env, "default")
        fallback = active is not None or canary is not None

    version = active
    if not version:
        raise RegistryError(
            f"no active version of {tenant}/{name} in {env}/{region}",
            status=404,
            code="no_active_deployment",
        )

    is_canary = False
    if (
        canary
        and routing_key
        and _pick_canary(
            routing_key, tenant, name, env, region, int(canary.get("canary_weight") or 0)
        )
    ):
        version = canary
        is_canary = True

    signer = get_signer(settings)
    now = datetime.now(UTC)
    expires_at = now + timedelta(seconds=settings.resolve_ttl_seconds)
    signed_payload = build_signed_payload(
        agent=name,
        tenant=tenant,
        version=version["semver"],
        env=env,
        manifest_hash=version["manifest_hash"],
        expires_at=expires_at.isoformat(),
        region=region,
    )
    signature = signer.sign(signed_payload)
    grant = issue_grant(
        signer=get_grant_signer(settings),
        agent=name,
        tenant=tenant,
        version=version["semver"],
        env=env,
        scopes=version["manifest_json"].get("data_scopes") or [],
        audience=version["manifest_json"].get("tools") or [],
        expires_at=now + timedelta(seconds=settings.resolve_grant_ttl_seconds),
    )

    # Her çözümleme denetim izine yazılır: kim, hangi sürümü, hangi ortamda.
    store.insert_audit(
        actor=actor,
        action="version.resolve",
        object_type="version",
        object_id=f"{tenant}/{name}@{version['semver']}",
        after_hash=version["manifest_hash"],
        detail={
            "env": env,
            "region": region,
            "version": version["semver"],
            "tenant": tenant,
            "canary": is_canary,
            "fallback": fallback,
        },
        source_ip=source_ip,
    )

    return {
        "agent": name,
        "tenant": tenant,
        "version": version["semver"],
        "env": env,
        "region": region,
        "canary": is_canary,
        "fallback": fallback,
        "manifest": version["manifest_json"],
        "manifest_hash": version["manifest_hash"],
        "signature": signature,
        "expires_at": expires_at.isoformat(),
        "grant": grant,
    }


def attest(
    *,
    tenant: str,
    name: str,
    env: str,
    version: str,
    manifest_hash: str,
    run_id: str,
    actor: str,
    region: str = "default",
    source_ip: str | None = None,
    outcome: str = "unknown",
    error_code: str | None = None,
    cost_usd: float | None = None,
) -> dict:
    """Runtime'ın yüklediği sürümü kaydeder; aktif deployment ile eşleşmezse fail-closed."""
    with transaction():
        agent = store.get_agent(tenant, name)
        if not agent:
            raise RegistryError(
                f"{tenant}/{name} is not registered", status=404, code="agent_not_found"
            )
        if agent["retired_at"]:
            raise RegistryError(
                "a retired agent cannot be attested", status=409, code="agent_retired"
            )
        settings = get_settings()
        candidates = [
            deployment
            for deployment in (
                store.get_active_deployment(agent["id"], env, region),
                store.get_canary_deployment(agent["id"], env, region),
            )
            if deployment
        ]
        if not candidates and settings.region_fallback and region != "default":
            candidates = [
                deployment
                for deployment in (
                    store.get_active_deployment(agent["id"], env, "default"),
                    store.get_canary_deployment(agent["id"], env, "default"),
                )
                if deployment
            ]
        if not candidates:
            raise RegistryError(
                f"no active version of {tenant}/{name} in {env}/{region}",
                status=404,
                code="no_active_deployment",
            )
        active = next(
            (
                deployment
                for deployment in candidates
                if deployment["semver"] == version and deployment["manifest_hash"] == manifest_hash
            ),
            None,
        )
        if active is None:
            raise RegistryError(
                "attestation does not match the active deployment",
                status=409,
                code="attestation_mismatch",
            )

        row = store.insert_attestation(
            agent_id=agent["id"],
            version_id=active["id"],
            tenant=tenant,
            env=env,
            region=region,
            manifest_hash=manifest_hash,
            run_id=run_id,
            reported_by=actor,
            outcome=outcome,
            error_code=error_code,
            cost_usd=cost_usd,
        )
        if row is None:
            return {"recorded": False, "run_id": run_id, "reason": "duplicate run_id"}

        store.insert_audit(
            actor=actor,
            action="version.attest",
            object_type="version",
            object_id=f"{tenant}/{name}@{version}",
            after_hash=manifest_hash,
            detail={
                "env": env,
                "region": region,
                "run_id": run_id,
                "outcome": outcome,
                "error_code": error_code,
            },
            source_ip=source_ip,
        )
    return {"recorded": True, "run_id": run_id, "attested_at": row["reported_at"]}
