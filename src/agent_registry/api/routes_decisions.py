"""Karar kayıtlarının okuma uçları: `docket explain` buradan beslenir."""

from fastapi import APIRouter, Query

from .. import store
from ..auth import require_tenant
from ..service import RegistryError
from .deps import PrincipalDep

router = APIRouter()


@router.get("/v1/decisions/{decision_id}")
def get_decision(decision_id: str, principal: PrincipalDep):
    row = store.get_decision(decision_id)
    if row is None:
        raise RegistryError(
            f"decision {decision_id} not found", status=404, code="decision_not_found"
        )
    if row["tenant"]:
        require_tenant(principal, row["tenant"])
    return row


@router.get("/v1/decisions")
def list_decisions(
    principal: PrincipalDep,
    tenant: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
):
    if tenant:
        require_tenant(principal, tenant)
    elif "*" not in principal.tenants and len(principal.tenants) == 1:
        tenant = next(iter(principal.tenants))
    return {"decisions": store.recent_decisions(tenant=tenant, limit=limit)}
