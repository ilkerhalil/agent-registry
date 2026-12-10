"""Acil durdurma: bir ajanı dondurmak, çözmek ve değişiklikleri imleçle yayınlamak."""

from .. import store
from ..db import transaction
from .common import RegistryError


def freeze(
    *, tenant: str, name: str, reason: str, actor: str, source_ip: str | None = None
) -> dict:
    """Ajanı dondurur; resolve 423 döner, koşan ajanlar revocation imlecinden görür."""
    if not reason.strip():
        raise RegistryError("a freeze needs a reason", status=422, code="reason_required")
    with transaction():
        agent = store.get_agent(tenant, name)
        if not agent:
            raise RegistryError(
                f"{tenant}/{name} is not registered", status=404, code="agent_not_found"
            )
        state = store.freeze_state(tenant=tenant, name=name)
        if state and state["frozen"]:
            raise RegistryError(
                f"{tenant}/{name} is already frozen",
                status=409,
                code="already_frozen",
                detail={"since": state["ts"], "reason": state["reason"]},
            )
        row = store.record_revocation(
            tenant=tenant, name=name, frozen=True, reason=reason, actor=actor
        )
        store.insert_audit(
            actor=actor,
            action="agent.freeze",
            object_type="agent",
            object_id=f"{tenant}/{name}",
            detail={"reason": reason},
            source_ip=source_ip,
        )
    return {
        "frozen": True,
        "tenant": tenant,
        "name": name,
        "reason": reason,
        "frozen_at": row["ts"],
        "cursor": row["id"],
    }


def unfreeze(*, tenant: str, name: str, actor: str, source_ip: str | None = None) -> dict:
    """Dondurmayı kaldırır. Dondurulmamış bir ajanı çözmek sessiz no-op değil, 409'dur."""
    with transaction():
        agent = store.get_agent(tenant, name)
        if not agent:
            raise RegistryError(
                f"{tenant}/{name} is not registered", status=404, code="agent_not_found"
            )
        state = store.freeze_state(tenant=tenant, name=name)
        if not state or not state["frozen"]:
            raise RegistryError(f"{tenant}/{name} is not frozen", status=409, code="not_frozen")
        row = store.record_revocation(
            tenant=tenant, name=name, frozen=False, reason=None, actor=actor
        )
        store.insert_audit(
            actor=actor,
            action="agent.unfreeze",
            object_type="agent",
            object_id=f"{tenant}/{name}",
            detail={"reason": state["reason"]},
            source_ip=source_ip,
        )
    return {
        "frozen": False,
        "tenant": tenant,
        "name": name,
        "unfrozen_at": row["ts"],
        "cursor": row["id"],
    }


def revocations(*, since: int = 0, limit: int = 500) -> dict:
    """İmleçten sonraki olaylar: koşan bir ajan `since`i kendi gördüğü yerde tutar."""
    changes = store.revocations_since(since, limit=limit)
    return {"cursor": store.max_revocation_id(), "changes": changes}


def frozen_agents(*, tenant: str | None = None) -> dict:
    rows = store.active_freezes(tenant=tenant)
    return {"frozen": rows, "count": len(rows), "cursor": store.max_revocation_id()}
