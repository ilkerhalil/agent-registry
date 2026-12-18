"""İmzalı çözümleme ve çalışma zamanı attestation'ı."""

import hashlib
from datetime import UTC, datetime, timedelta

from docket.payload import build_signed_payload

from .. import store
from ..config import get_settings
from ..db import transaction
from ..grants import issue_grant
from ..signers import get_grant_signer, get_signer
from .common import RegistryError


def _pick_canary(
    routing_key: str, tenant: str, name: str, env: str, region: str, weight: int
) -> bool:
    if weight <= 0:
        return False
    digest = hashlib.sha256(f"{routing_key}:{tenant}:{name}:{env}:{region}".encode()).hexdigest()
    return int(digest, 16) % 100 < weight


def region_chain(settings, region: str) -> list[str]:
    """İstenen bölge + açık failover zinciri + (açıksa) `default`."""
    chain = [region]
    for candidate in settings.region_failover.get(region, []):
        if candidate not in chain:
            chain.append(candidate)
    if settings.region_fallback and "default" not in chain:
        chain.append("default")
    return chain


def drain(
    *,
    tenant: str,
    name: str,
    env: str,
    region: str,
    actor: str,
    source_ip: str | None = None,
) -> dict:
    """Bir bölgedeki deployment'ı çeker; resolve artık o bölgeyi seçmez.

    Drain geri alınmaz: bölgeyi yeniden açmak yeni bir terfi (promote) işidir.
    """
    with transaction():
        agent = store.get_agent(tenant, name)
        if not agent:
            raise RegistryError(
                f"{tenant}/{name} is not registered", status=404, code="agent_not_found"
            )
        row = store.set_deployment_status(agent["id"], env, region, "draining")
        if row is None:
            raise RegistryError(
                f"{tenant}/{name} has no active deployment in {env}/{region}",
                status=404,
                code="deployment_not_found",
            )
        store.insert_audit(
            actor=actor,
            action="deployment.drain",
            object_type="agent",
            object_id=f"{tenant}/{name}",
            detail={"env": env, "region": region},
            source_ip=source_ip,
        )
    return {"drained": True, "env": env, "region": region}


def resolve(
    *,
    tenant: str,
    name: str,
    env: str = "prod",
    region: str = "default",
    routing_key: str | None = None,
    actor: str = "runtime",
    source_ip: str | None = None,
    subject_type: str | None = None,
    subject: str | None = None,
) -> dict:
    agent = store.get_agent(tenant, name)
    if not agent:
        raise RegistryError(
            f"{tenant}/{name} is not registered", status=404, code="agent_not_found"
        )
    if agent["retired_at"]:
        raise RegistryError(f"{tenant}/{name} is retired", status=404, code="agent_retired")

    # Acil durdurma: önce bütün kiracı, sonra tek ajan. 423 — kimlik doğru, kaynak kilitli.
    tenant_state = store.freeze_state(tenant=tenant, name="*")
    if tenant_state and tenant_state["frozen"]:
        raise RegistryError(
            f"tenant {tenant} is frozen",
            status=423,
            code="tenant_frozen",
            detail={
                "scope": "tenant",
                "reason": tenant_state["reason"],
                "frozen_at": tenant_state["ts"],
                "frozen_by": tenant_state["actor"],
            },
        )

    state = store.freeze_state(tenant=tenant, name=name)
    if state and state["frozen"]:
        raise RegistryError(
            f"{tenant}/{name} is frozen",
            status=423,
            code="agent_frozen",
            detail={
                "reason": state["reason"],
                "frozen_at": state["ts"],
                "frozen_by": state["actor"],
            },
        )

    settings = get_settings()
    chain = region_chain(settings, region)
    active = canary = None
    served_region = None
    for candidate in chain:
        active = store.get_active_deployment(agent["id"], env, candidate)
        canary = store.get_canary_deployment(agent["id"], env, candidate)
        if active or canary:
            served_region = candidate
            break
    fallback = served_region is not None and served_region != region

    version = active
    if not version:
        raise RegistryError(
            f"no active version of {tenant}/{name} in {env}/{' or '.join(chain)}",
            status=404,
            code="no_active_deployment",
            detail={"regions_tried": chain},
        )

    is_canary = False
    if (
        canary
        and routing_key
        and _pick_canary(
            routing_key,
            tenant,
            name,
            env,
            served_region or region,
            int(canary.get("canary_weight") or 0),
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
            "region": served_region or region,
            "requested_region": region,
            "version": version["semver"],
            "tenant": tenant,
            "canary": is_canary,
            "fallback": fallback,
            "region_chain": chain,
            **({"subject_type": subject_type, "subject": subject} if subject else {}),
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
        # İmza istenen bölgeyi kapsar; hangi bölgenin servis ettiği ayrı alanda.
        "served_region": served_region or region,
        "region_chain": chain,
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
    subject_type: str | None = None,
    subject: str | None = None,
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
            subject_type=subject_type,
            subject=subject,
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
                **({"subject_type": subject_type, "subject": subject} if subject else {}),
            },
            source_ip=source_ip,
        )
    return {"recorded": True, "run_id": run_id, "attested_at": row["reported_at"]}
