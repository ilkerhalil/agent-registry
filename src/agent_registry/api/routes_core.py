"""Sağlık, ajan ve sürüm yaşam döngüsü uçları."""

from typing import Any

from fastapi import APIRouter, Query
from fastapi.responses import HTMLResponse, JSONResponse

from .. import service
from ..auth import AuthError, require_role, require_tenant
from ..db import ping
from ..web import index_html
from .deps import PrincipalDep
from .schemas import AgentCreate, PromoteIn, VersionCreate

router = APIRouter()


@router.get("/healthz")
def healthz():
    return {"status": "ok"}


@router.get("/readyz")
def readyz():
    """Readiness: veritabanı erişilebilir mi? Probe'lar için auth'suz."""
    try:
        ping()
    except Exception:  # noqa: BLE001 - hazır değilse tek yanıt
        return JSONResponse(status_code=503, content={"status": "unavailable"})
    return {"status": "ok"}


@router.get("/ui", response_class=HTMLResponse, include_in_schema=False)
def ui():
    """Statik kabuk: veri içermez, çağrıları tarayıcı kullanıcının anahtarıyla yapar."""
    return HTMLResponse(index_html())


@router.post("/v1/agents", status_code=201)
def create_agent(body: AgentCreate, principal: PrincipalDep):
    require_role(principal, "publisher")
    require_tenant(principal, body.tenant)
    return service.register_agent(
        tenant=body.tenant,
        name=body.name,
        owner_team=body.owner_team,
        purpose=body.purpose,
        actor=principal.actor,
        criticality=body.criticality,
        data_classification=body.data_classification,
    )


@router.get("/v1/agents")
def list_agents(
    principal: PrincipalDep,
    tenant: str | None = Query(default=None),
    owner: str | None = Query(default=None),
    stale: bool | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    require_role(principal, "publisher", "security")
    if tenant:
        require_tenant(principal, tenant)
    elif "*" not in principal.tenants:
        if len(principal.tenants) != 1:
            raise AuthError("tenant parametresi gerekli", status=400, code="tenant_required")
        tenant = next(iter(principal.tenants))
    return service.inventory_page(
        tenant=tenant, owner=owner, stale=stale, limit=limit, offset=offset
    )


@router.post("/v1/agents/{tenant}/{name}/versions", status_code=201)
def create_version(
    tenant: str,
    name: str,
    body: VersionCreate,
    principal: PrincipalDep,
):
    require_role(principal, "publisher")
    require_tenant(principal, tenant)
    return service.create_version(
        tenant=tenant,
        name=name,
        manifest=body.manifest,
        actor=principal.actor,
        git_commit=body.git_commit,
    )


@router.get("/v1/agents/{tenant}/{name}/versions/{semver}/eval")
def eval_evidence(tenant: str, name: str, semver: str, principal: PrincipalDep):
    require_role(principal, "publisher", "security")
    require_tenant(principal, tenant)
    return service.eval_evidence(tenant=tenant, name=name, semver=semver)


@router.post("/v1/agents/{tenant}/{name}/versions/{semver}:validate")
def validate_version(
    tenant: str,
    name: str,
    semver: str,
    body: dict[str, Any],
    principal: PrincipalDep,
):
    require_role(principal, "publisher")
    require_tenant(principal, tenant)
    return service.validate_version(
        tenant=tenant,
        name=name,
        semver=semver,
        eval_result=body,
        actor=principal.actor,
    )


@router.post("/v1/agents/{tenant}/{name}/deployments/{env}/{region}:drain")
def drain_deployment(
    tenant: str,
    name: str,
    env: str,
    region: str,
    principal: PrincipalDep,
):
    """Bölgeyi trafikten çıkarır: resolve o bölgeyi atlar, zincirdeki sıradakine düşer."""
    require_role(principal, "publisher")
    require_tenant(principal, tenant)
    return service.drain(tenant=tenant, name=name, env=env, region=region, actor=principal.actor)


@router.post("/v1/agents/{tenant}/{name}/versions/{semver}:promote")
def promote_version(
    tenant: str,
    name: str,
    semver: str,
    body: PromoteIn,
    principal: PrincipalDep,
):
    require_role(principal, "publisher")
    require_tenant(principal, tenant)
    return service.promote_version(
        tenant=tenant,
        name=name,
        semver=semver,
        actor=principal.actor,
        env=body.env,
        region=body.region,
        canary_weight=body.canary_weight,
    )


@router.post("/v1/promotions/{promotion_id}/approve")
def approve_promotion(promotion_id: int, principal: PrincipalDep):
    """Onay ucu rol etiketli onaya açıktır: güvenlik ve uyum rolleri de onaylayabilir."""
    require_role(principal, "publisher", "security", "compliance")
    context = service.promotion_context(promotion_id)
    require_tenant(principal, context["tenant"])
    return service.approve_promotion(
        promotion_id=promotion_id, actor=principal.actor, roles=sorted(principal.roles)
    )


@router.post("/v1/agents/{tenant}/{name}/versions/{semver}:rollback")
def rollback_version(
    tenant: str,
    name: str,
    semver: str,
    principal: PrincipalDep,
    body: PromoteIn | None = None,
):
    require_role(principal, "publisher")
    require_tenant(principal, tenant)
    return service.rollback_version(
        tenant=tenant,
        name=name,
        semver=semver,
        actor=principal.actor,
        env=body.env if body else "prod",
    )


@router.post("/v1/agents/{tenant}/{name}/versions/{semver}:deprecate")
def deprecate_version(
    tenant: str,
    name: str,
    semver: str,
    principal: PrincipalDep,
):
    require_role(principal, "publisher")
    require_tenant(principal, tenant)
    return service.transition(
        tenant=tenant, name=name, semver=semver, target="deprecated", actor=principal.actor
    )


@router.post("/v1/agents/{tenant}/{name}/versions/{semver}:retire")
def retire_version(
    tenant: str,
    name: str,
    semver: str,
    principal: PrincipalDep,
):
    require_role(principal, "publisher")
    require_tenant(principal, tenant)
    return service.transition(
        tenant=tenant, name=name, semver=semver, target="retired", actor=principal.actor
    )


@router.post("/v1/agents/{tenant}/{name}/versions/{semver}:block")
def block_version(
    tenant: str,
    name: str,
    semver: str,
    principal: PrincipalDep,
):
    require_role(principal, "security")
    require_tenant(principal, tenant)
    return service.transition(
        tenant=tenant, name=name, semver=semver, target="blocked", actor=principal.actor
    )


@router.post("/v1/agents/{tenant}/{name}:retire")
def retire_agent(tenant: str, name: str, principal: PrincipalDep):
    require_role(principal, "publisher")
    require_tenant(principal, tenant)
    return service.retire_agent(tenant=tenant, name=name, actor=principal.actor)
