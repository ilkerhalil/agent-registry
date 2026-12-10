"""Acil durdurma ve harcama uçları."""

from fastapi import APIRouter, Query

from .. import service
from ..auth import require_role, require_tenant
from .deps import PrincipalDep
from .schemas import FreezeIn

router = APIRouter()


@router.post("/v1/agents/{tenant}/{name}:freeze")
def freeze(tenant: str, name: str, body: FreezeIn, principal: PrincipalDep):
    """Dondurulmuş ajan çözümlenmez (423); koşan ajanlar imleçten görür."""
    require_role(principal, "security")
    require_tenant(principal, tenant)
    return service.freeze(tenant=tenant, name=name, reason=body.reason, actor=principal.actor)


@router.post("/v1/agents/{tenant}/{name}:unfreeze")
def unfreeze(tenant: str, name: str, principal: PrincipalDep):
    require_role(principal, "security")
    require_tenant(principal, tenant)
    return service.unfreeze(tenant=tenant, name=name, actor=principal.actor)


@router.post("/v1/tenants/{tenant}:freeze")
def freeze_tenant(tenant: str, body: FreezeIn, principal: PrincipalDep):
    """Kiracı geneli acil durdurma: tek olay, bütün ajanlar 423 alır."""
    require_role(principal, "security")
    require_tenant(principal, tenant)
    return service.freeze_tenant(tenant=tenant, reason=body.reason, actor=principal.actor)


@router.post("/v1/tenants/{tenant}:unfreeze")
def unfreeze_tenant(tenant: str, principal: PrincipalDep):
    require_role(principal, "security")
    require_tenant(principal, tenant)
    return service.unfreeze_tenant(tenant=tenant, actor=principal.actor)


@router.get("/v1/revocations")
def revocations(
    principal: PrincipalDep,
    since: int = Query(default=0, ge=0),
    limit: int = Query(default=500, ge=1, le=1000),
):
    """`since` imlecinden sonraki dondurma/çözme olayları (koşan ajanlar bunu çeker)."""
    require_role(principal, "runtime", "security", "publisher")
    return service.revocations(since=since, limit=limit)


@router.get("/v1/frozen")
def frozen(principal: PrincipalDep, tenant: str | None = Query(default=None)):
    require_role(principal, "runtime", "security", "publisher")
    if tenant:
        require_tenant(principal, tenant)
    elif "*" not in principal.tenants and len(principal.tenants) == 1:
        tenant = next(iter(principal.tenants))
    return service.frozen_agents(tenant=tenant)


@router.get("/v1/spend")
def spend(
    principal: PrincipalDep,
    tenant: str | None = Query(default=None),
    since: str | None = Query(default=None, description="ISO-8601, timezone required"),
    until: str | None = Query(default=None, description="ISO-8601, timezone required"),
):
    """Koşu kayıtlarındaki maliyetten türetilen harcama: kiracı, ajan, model."""
    require_role(principal, "security", "publisher")
    if tenant:
        require_tenant(principal, tenant)
        resolved = tenant
    else:
        if "*" in principal.tenants or len(principal.tenants) != 1:
            raise service.RegistryError(
                "tenant is required for this key", status=422, code="tenant_required"
            )
        resolved = next(iter(principal.tenants))
    return service.spend(tenant=resolved, since=since, until=until)
