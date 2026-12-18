"""Acil durdurma: ajan ya da bütün kiracı; çözmek ve değişiklikleri imleçle yayınlamak.

Kiracı geneli dondurma `name = "*"` olarak yazılır: tek tablo, tek imleç, ek şema yok. `resolve`
önce kiracıyı, sonra ajanı sorar; kiracı donmuşsa tek tek ajan dondurmaya gerek kalmaz.
"""

from datetime import UTC, datetime, timedelta

from .. import store
from ..config import get_settings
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


def request_unfreeze(
    *,
    tenant: str,
    name: str,
    actor: str,
    reason: str | None = None,
    source_ip: str | None = None,
) -> dict:
    """Sahip ekibin çözme talebi: dondurmayı tek başına kaldırmaya yetmez, güvenlik onaylar."""
    settings = get_settings()
    with transaction():
        agent = store.get_agent(tenant, name)
        if not agent:
            raise RegistryError(
                f"{tenant}/{name} is not registered", status=404, code="agent_not_found"
            )
        state = store.freeze_state(tenant=tenant, name=name)
        if not state or not state["frozen"]:
            raise RegistryError(f"{tenant}/{name} is not frozen", status=409, code="not_frozen")
        now = datetime.now(UTC)
        existing = store.open_unfreeze_request(tenant, name)
        if existing is not None and existing["expires_at"] > now:
            return {
                "status": "pending",
                "request_id": existing["id"],
                "tenant": tenant,
                "name": name,
                "requested_by": existing["requested_by"],
                "expires_at": existing["expires_at"],
                "reused": True,
            }
        expires_at = now + timedelta(minutes=settings.unfreeze_request_ttl_minutes)
        row = store.create_unfreeze_request(
            tenant=tenant, agent=name, requested_by=actor, reason=reason, expires_at=expires_at
        )
        store.insert_audit(
            actor=actor,
            action="agent.unfreeze_requested",
            object_type="agent",
            object_id=f"{tenant}/{name}",
            detail={
                "request_id": row["id"],
                "reason": reason,
                "expires_at": row["expires_at"].isoformat(),
            },
            source_ip=source_ip,
        )
    return {
        "status": "pending",
        "request_id": row["id"],
        "tenant": tenant,
        "name": name,
        "requested_by": actor,
        "expires_at": row["expires_at"],
    }


def unfreeze(
    *,
    tenant: str,
    name: str,
    actor: str,
    request_id: int | None = None,
    source_ip: str | None = None,
) -> dict:
    """Dondurmayı iki aktörle kaldırır: biri `:request-unfreeze` ile ister, öteki onaylar.

    Dondurulmamış bir ajanı çözmek sessiz no-op değil, 409'dur. Tek başına çözmek de öyle:
    `request_id` yoksa `second_approver_required` döner.
    """
    if request_id is None:
        raise RegistryError(
            "unfreezing needs two people: a publisher requests it with :request-unfreeze and a "
            "security approver confirms with :unfreeze?request_id=…",
            status=409,
            code="second_approver_required",
        )
    with transaction():
        agent = store.get_agent(tenant, name)
        if not agent:
            raise RegistryError(
                f"{tenant}/{name} is not registered", status=404, code="agent_not_found"
            )
        state = store.freeze_state(tenant=tenant, name=name)
        if not state or not state["frozen"]:
            raise RegistryError(f"{tenant}/{name} is not frozen", status=409, code="not_frozen")
        request = store.get_unfreeze_request(request_id)
        if request is None or request["tenant"] != tenant or request["agent"] != name:
            raise RegistryError(
                f"unfreeze request {request_id} does not belong to {tenant}/{name}",
                status=404,
                code="unfreeze_request_not_found",
            )
        if request["status"] != "pending":
            raise RegistryError(
                f"unfreeze request is not pending (current: {request['status']})",
                status=409,
                code="unfreeze_request_not_pending",
            )
        if request["expires_at"] <= datetime.now(UTC):
            store.close_unfreeze_request(request_id, "expired")
            raise RegistryError(
                "the unfreeze request has expired", status=409, code="unfreeze_request_expired"
            )
        if request["requested_by"] == actor:
            raise RegistryError(
                "the requester cannot approve their own unfreeze request",
                status=409,
                code="self_approval",
            )
        row = store.record_revocation(
            tenant=tenant, name=name, frozen=False, reason=None, actor=actor
        )
        store.close_unfreeze_request(request_id, "approved", approved_by=actor)
        store.insert_audit(
            actor=actor,
            action="agent.unfreeze",
            object_type="agent",
            object_id=f"{tenant}/{name}",
            detail={
                "reason": state["reason"],
                "request_id": request_id,
                "requested_by": request["requested_by"],
            },
            source_ip=source_ip,
        )
    return {
        "frozen": False,
        "tenant": tenant,
        "name": name,
        "unfrozen_at": row["ts"],
        "cursor": row["id"],
        "request_id": request_id,
        "approved_by": actor,
        "requested_by": request["requested_by"],
    }


def freeze_tenant(*, tenant: str, reason: str, actor: str) -> dict:
    """Bütün kiracıyı dondurur: acil durumda tek komut, tek olay."""
    if not reason.strip():
        raise RegistryError("a freeze needs a reason", status=422, code="reason_required")
    with transaction():
        state = store.freeze_state(tenant=tenant, name="*")
        if state and state["frozen"]:
            raise RegistryError(
                f"tenant {tenant} is already frozen",
                status=409,
                code="already_frozen",
                detail={"since": state["ts"], "reason": state["reason"]},
            )
        row = store.record_revocation(
            tenant=tenant, name="*", frozen=True, reason=reason, actor=actor
        )
        store.insert_audit(
            actor=actor,
            action="tenant.freeze",
            object_type="tenant",
            object_id=tenant,
            detail={"reason": reason},
        )
    return {
        "frozen": True,
        "scope": "tenant",
        "tenant": tenant,
        "reason": reason,
        "frozen_at": row["ts"],
        "cursor": row["id"],
    }


def unfreeze_tenant(*, tenant: str, actor: str) -> dict:
    with transaction():
        state = store.freeze_state(tenant=tenant, name="*")
        if not state or not state["frozen"]:
            raise RegistryError(f"tenant {tenant} is not frozen", status=409, code="not_frozen")
        row = store.record_revocation(
            tenant=tenant, name="*", frozen=False, reason=None, actor=actor
        )
        store.insert_audit(
            actor=actor,
            action="tenant.unfreeze",
            object_type="tenant",
            object_id=tenant,
            detail={"reason": state["reason"]},
        )
    return {
        "frozen": False,
        "scope": "tenant",
        "tenant": tenant,
        "unfrozen_at": row["ts"],
        "cursor": row["id"],
    }


def revocations(*, since: int = 0, limit: int = 500) -> dict:
    """İmleçten sonraki olaylar: koşan bir ajan `since`i kendi gördüğü yerde tutar."""
    changes = store.revocations_since(since, limit=limit)
    return {"cursor": store.max_revocation_id(), "changes": changes}


def frozen_agents(*, tenant: str | None = None) -> dict:
    rows = store.active_freezes(tenant=tenant)
    for row in rows:
        row["scope"] = "tenant" if row["name"] == "*" else "agent"
    return {"frozen": rows, "count": len(rows), "cursor": store.max_revocation_id()}
