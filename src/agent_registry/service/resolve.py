"""İmzalı çözümleme ve çalışma zamanı attestation'ı."""

import json
from datetime import UTC, datetime, timedelta

from .. import store
from ..config import get_settings
from ..db import transaction
from ..grants import issue_grant
from ..signers import get_signer
from .common import RegistryError


def build_signed_payload(
    *,
    agent: str,
    tenant: str,
    version: str,
    env: str,
    manifest_hash: str,
    expires_at: str,
) -> str:
    """resolve yanıtının imzalanan gövdesi — runtime da aynı biçimi doğrular."""
    return json.dumps(
        {
            "agent": agent,
            "tenant": tenant,
            "version": version,
            "env": env,
            "manifest_hash": manifest_hash,
            "expires_at": expires_at,
        },
        sort_keys=True,
        separators=(",", ":"),
    )


def resolve(
    *,
    tenant: str,
    name: str,
    env: str = "prod",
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
    version = store.get_active_deployment(agent["id"], env)
    if not version:
        raise RegistryError(
            f"no active version of {tenant}/{name} in {env}",
            status=404,
            code="no_active_deployment",
        )

    settings = get_settings()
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
    )
    signature = signer.sign(signed_payload)
    grant = issue_grant(
        signer=signer,
        agent=name,
        tenant=tenant,
        version=version["semver"],
        env=env,
        scopes=version["manifest_json"].get("data_scopes") or [],
        expires_at=now + timedelta(seconds=settings.resolve_grant_ttl_seconds),
    )

    # Her çözümleme denetim izine yazılır: kim, hangi sürümü, hangi ortamda.
    store.insert_audit(
        actor=actor,
        action="version.resolve",
        object_type="version",
        object_id=f"{tenant}/{name}@{version['semver']}",
        after_hash=version["manifest_hash"],
        detail={"env": env, "version": version["semver"], "tenant": tenant},
        source_ip=source_ip,
    )

    return {
        "agent": name,
        "tenant": tenant,
        "version": version["semver"],
        "env": env,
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
    source_ip: str | None = None,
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
        active = store.get_active_deployment(agent["id"], env)
        if not active:
            raise RegistryError(
                f"no active version of {tenant}/{name} in {env}",
                status=404,
                code="no_active_deployment",
            )
        if active["semver"] != version or active["manifest_hash"] != manifest_hash:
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
            region=active.get("region") or "default",
            manifest_hash=manifest_hash,
            run_id=run_id,
            reported_by=actor,
        )
        if row is None:
            return {"recorded": False, "run_id": run_id, "reason": "duplicate run_id"}

        store.insert_audit(
            actor=actor,
            action="version.attest",
            object_type="version",
            object_id=f"{tenant}/{name}@{version}",
            after_hash=manifest_hash,
            detail={"env": env, "run_id": run_id},
            source_ip=source_ip,
        )
    return {"recorded": True, "run_id": run_id, "attested_at": row["reported_at"]}
