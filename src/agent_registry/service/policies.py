"""Policy-as-code servis kuralları."""

from typing import Any

from .. import store
from ..db import transaction
from ..policy import policy_hash, validate_rules
from .common import RegistryError


def upsert_policy(
    *,
    tenant: str,
    name: str,
    rules: dict[str, Any],
    actor: str,
    source_ip: str | None = None,
) -> dict:
    problems = validate_rules(rules)
    if problems:
        raise RegistryError(
            "policy rules are invalid",
            status=422,
            code="invalid_policy",
            detail={"problems": problems},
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
