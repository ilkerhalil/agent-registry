"""Karar kayıtlarının okuma uçları: `docket explain` buradan beslenir."""

from fastapi import APIRouter, Query

from .. import store
from ..auth import require_tenant
from ..service import RegistryError
from .deps import PrincipalDep, list_tenant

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
    return {"decisions": store.recent_decisions(tenant=list_tenant(principal, tenant), limit=limit)}
