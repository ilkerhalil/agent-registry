"""Policy-as-code servis kuralları."""

from typing import Any

from .. import store
from ..db import transaction
from ..policy import policy_hash
from .common import RegistryError


def upsert_policy(
    *,
    tenant: str,
    name: str,
    rules: dict[str, Any],
    actor: str,
    source_ip: str | None = None,
) -> dict:
    if not isinstance(rules, dict) or not rules:
        raise RegistryError(
            "policy rules must be a non-empty object", status=422, code="invalid_policy"
        )
    digest = policy_hash(rules)
    with transaction():
        row = store.insert_policy(
            tenant=tenant, name=name, rules=rules, digest=digest, created_by=actor
        )
        store.insert_audit(
            actor=actor,
            action="policy.upsert",
            object_type="policy",
            object_id=f"{tenant}/{name}@{row['version']}",
            after_hash=digest,
            detail={"tenant": tenant, "name": name, "version": row["version"]},
            source_ip=source_ip,
        )
    return row


def list_policies(tenant: str | None = None) -> list[dict]:
    return store.list_policies(tenant)
