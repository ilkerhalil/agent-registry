"""Okuma uçları: ajan ayrıntısı, sürümler, dağıtımlar, terfi geçmişi.

`/ui` bu uçların üzerine kurulu; CLI de aynı yanıtları kullanabilir. Hepsi kiracı sınırını
`require_tenant` ile korur — UI'ın "yanlış kiracıyı göster" hatası bir yetki hatası olur.
"""

from fastapi import APIRouter, Query

from .. import service
from ..auth import require_role, require_tenant
from .deps import PrincipalDep

router = APIRouter(tags=["inspect"])

READ_ROLES = ("publisher", "security")


@router.get("/v1/agents/{tenant}/{name}")
def get_agent(tenant: str, name: str, principal: PrincipalDep):
    """Tek çağrıda ajanın özeti: aktif sürüm, kapsamlar, sayaçlar, dondurma durumu."""
    require_role(principal, *READ_ROLES)
    require_tenant(principal, tenant)
    return service.agent_detail(tenant=tenant, name=name)


@router.get("/v1/agents/{tenant}/{name}/versions")
def list_versions(tenant: str, name: str, principal: PrincipalDep):
    require_role(principal, *READ_ROLES)
    require_tenant(principal, tenant)
    return service.agent_versions(tenant=tenant, name=name)


@router.get("/v1/agents/{tenant}/{name}/deployments")
def list_deployments(tenant: str, name: str, principal: PrincipalDep):
    require_role(principal, *READ_ROLES)
    require_tenant(principal, tenant)
    return service.agent_deployments(tenant=tenant, name=name)


@router.get("/v1/agents/{tenant}/{name}/promotions")
def list_promotions(
    tenant: str,
    name: str,
    principal: PrincipalDep,
    limit: int = Query(default=50, ge=1, le=200),
):
    require_role(principal, *READ_ROLES)
    require_tenant(principal, tenant)
    return service.agent_promotions(tenant=tenant, name=name, limit=limit)
