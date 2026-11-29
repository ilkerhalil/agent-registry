"""İmzalı çözümleme ve çalışma zamanı attestation'ı."""

import json
from datetime import UTC, datetime, timedelta

from .. import store
from ..config import get_settings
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


def resolve(*, tenant: str, name: str, env: str = "prod") -> dict:
    agent = store.get_agent(tenant, name)
    if not agent:
        raise RegistryError(
            f"{tenant}/{name} is not registered", status=404, code="agent_not_found"
        )
    version = store.get_active_deployment(agent["id"], env)
    if not version:
        raise RegistryError(
            f"no active version of {tenant}/{name} in {env}",
            status=404,
            code="no_active_deployment",
        )

    expires_at = datetime.now(UTC) + timedelta(seconds=get_settings().resolve_ttl_seconds)
    signed_payload = build_signed_payload(
        agent=name,
        tenant=tenant,
        version=version["semver"],
        env=env,
        manifest_hash=version["manifest_hash"],
        expires_at=expires_at.isoformat(),
    )
    signature = get_signer(get_settings()).sign(signed_payload)

    return {
        "agent": name,
        "tenant": tenant,
        "version": version["semver"],
        "env": env,
        "manifest": version["manifest_json"],
        "manifest_hash": version["manifest_hash"],
        "signature": signature,
        "expires_at": expires_at.isoformat(),
    }
