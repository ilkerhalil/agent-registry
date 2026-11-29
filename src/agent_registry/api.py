"""REST API — yedi uç nokta."""

import json
from datetime import datetime
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, Query
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from psycopg.errors import IntegrityError
from pydantic import BaseModel, Field

from . import service, store
from .auth import (
    AuthError,
    Principal,
    authenticate,
    principal_from_client_cert,
    require_role,
    require_tenant,
)
from .config import get_settings
from .db import ping
from .grants import GrantError, verify_grant
from .manifest import AgentManifest
from .middleware import BodySizeLimitMiddleware, RateLimitMiddleware
from .observability import RequestContextMiddleware, setup_telemetry
from .service import RegistryError
from .signers import get_signer
from .ui import UI_HTML

app = FastAPI(title="Agent Registry", version="0.2.0")
app.add_middleware(BodySizeLimitMiddleware)
app.add_middleware(RateLimitMiddleware)
app.add_middleware(RequestContextMiddleware)
setup_telemetry(app)


# ------------------------------------------------------------------------ modeller


class AgentCreate(BaseModel):
    name: str
    tenant: str
    owner_team: str
    purpose: str = Field(min_length=10)
    criticality: str = "standard"
    data_classification: str = "internal"


class VersionCreate(BaseModel):
    manifest: AgentManifest
    git_commit: str | None = None


# Eval gövdesi bilinçli olarak ham dict: kanıt kuralları eval_result.py'de tek yerde
# yaşıyor. Pydantic modeli kullanınca `dataset_hash` gibi alanlar sessizce düşüyordu.


class PromoteIn(BaseModel):
    env: str = "prod"
    region: str = "default"
    canary_weight: int = Field(default=0, ge=0, le=100)


def _principal(
    authorization: str | None = Header(default=None),
    x_client_cert_subject: str | None = Header(default=None),
    x_client_cert_roles: str | None = Header(default=None),
    x_client_cert_tenants: str | None = Header(default=None),
) -> Principal:
    if authorization and authorization.startswith("Bearer "):
        return authenticate(authorization.removeprefix("Bearer ").strip())
    if x_client_cert_subject and get_settings().trust_client_cert_header:
        return principal_from_client_cert(
            x_client_cert_subject,
            x_client_cert_roles or "",
            x_client_cert_tenants or "",
        )
    raise AuthError("Bearer API key required")


PrincipalDep = Annotated[Principal, Depends(_principal)]


@app.exception_handler(IntegrityError)
async def _integrity_error(_request, exc: IntegrityError):
    """Yarış koşulu: DB kısıtı son savunma hattı."""
    return JSONResponse(
        status_code=409,
        content={"error": "constraint_violation", "message": str(exc).splitlines()[0]},
    )


@app.exception_handler(RegistryError)
async def _registry_error(_request, exc: RegistryError):
    return JSONResponse(
        status_code=exc.status,
        content={"error": exc.code, "message": exc.message},
    )


@app.exception_handler(AuthError)
async def _auth_error(_request, exc: AuthError):
    headers = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else None
    return JSONResponse(
        status_code=exc.status,
        content={"error": exc.code, "message": exc.message},
        headers=headers,
    )


# ------------------------------------------------------------------------ uç noktalar


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.get("/readyz")
def readyz():
    """Readiness: veritabanı erişilebilir mi? Probe'lar için auth'suz."""
    try:
        ping()
    except Exception:  # noqa: BLE001 - hazır değilse tek yanıt
        return JSONResponse(status_code=503, content={"status": "unavailable"})
    return {"status": "ok"}


@app.get("/ui", response_class=HTMLResponse, include_in_schema=False)
def ui():
    """Statik kabuk: veri içermez, çağrıları tarayıcı kullanıcının anahtarıyla yapar."""
    return HTMLResponse(UI_HTML)


@app.post("/v1/agents", status_code=201)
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


@app.get("/v1/agents")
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


@app.post("/v1/agents/{tenant}/{name}/versions", status_code=201)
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


@app.get("/v1/agents/{tenant}/{name}/versions/{semver}/eval")
def eval_evidence(tenant: str, name: str, semver: str, principal: PrincipalDep):
    require_role(principal, "publisher", "security")
    require_tenant(principal, tenant)
    return service.eval_evidence(tenant=tenant, name=name, semver=semver)


@app.post("/v1/agents/{tenant}/{name}/versions/{semver}:validate")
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


@app.post("/v1/agents/{tenant}/{name}/versions/{semver}:promote")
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


@app.post("/v1/promotions/{promotion_id}/approve")
def approve_promotion(promotion_id: int, principal: PrincipalDep):
    require_role(principal, "publisher")
    context = service.promotion_context(promotion_id)
    require_tenant(principal, context["tenant"])
    return service.approve_promotion(promotion_id=promotion_id, actor=principal.actor)


@app.post("/v1/agents/{tenant}/{name}/versions/{semver}:rollback")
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


@app.post("/v1/agents/{tenant}/{name}/versions/{semver}:deprecate")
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


@app.post("/v1/agents/{tenant}/{name}/versions/{semver}:retire")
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


@app.post("/v1/agents/{tenant}/{name}/versions/{semver}:block")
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


@app.post("/v1/agents/{tenant}/{name}:retire")
def retire_agent(tenant: str, name: str, principal: PrincipalDep):
    require_role(principal, "publisher")
    require_tenant(principal, tenant)
    return service.retire_agent(tenant=tenant, name=name, actor=principal.actor)


@app.get("/v1/agents/{tenant}/{name}/resolve")
def resolve(
    tenant: str,
    name: str,
    principal: PrincipalDep,
    env: str = Query(default="prod"),
    region: str = Query(default="default"),
    routing_key: str | None = Query(default=None),
):
    require_role(principal, "runtime", "publisher")
    require_tenant(principal, tenant)
    return service.resolve(
        tenant=tenant,
        name=name,
        env=env,
        region=region,
        routing_key=routing_key,
        actor=principal.actor,
    )


class AttestIn(BaseModel):
    version: str = Field(min_length=1)
    manifest_hash: str = Field(min_length=1)
    env: str = "prod"
    region: str = "default"
    run_id: str = Field(min_length=1, max_length=200)


@app.post("/v1/agents/{tenant}/{name}/attest")
def attest(tenant: str, name: str, body: AttestIn, principal: PrincipalDep):
    require_role(principal, "runtime")
    require_tenant(principal, tenant)
    return service.attest(
        tenant=tenant,
        name=name,
        env=body.env,
        region=body.region,
        version=body.version,
        manifest_hash=body.manifest_hash,
        run_id=body.run_id,
        actor=principal.actor,
    )


class GrantVerifyIn(BaseModel):
    token: str = Field(min_length=1)
    audience: str | None = None


@app.post("/v1/grants/verify")
def verify_grant_endpoint(body: GrantVerifyIn, principal: PrincipalDep):
    """Araçlar imzalama anahtarını taşımadan grant'ı registry'ye doğrulatabilir."""
    require_role(principal, "runtime", "security")
    try:
        payload = verify_grant(body.token, get_signer(get_settings()), audience=body.audience)
    except GrantError as exc:
        raise AuthError(str(exc), status=401, code="invalid_grant") from exc
    require_tenant(principal, payload["tenant"])
    return payload


# ------------------------------------------------------------------ kataloglar (M2)


def _catalog_tenant(principal: Principal, tenant: str | None) -> str:
    """Yazma/okuma hedefi: açık tenant, yoksa anahtarın tek kiracısı, o da yoksa global."""
    if tenant:
        require_tenant(principal, tenant)
        return tenant
    if "*" in principal.tenants:
        return "*"
    if len(principal.tenants) == 1:
        return next(iter(principal.tenants))
    raise AuthError("tenant parametresi gerekli", status=400, code="tenant_required")


class ToolIn(BaseModel):
    owner: str = Field(min_length=1)
    description: str = ""


class ModelIn(BaseModel):
    provider: str = Field(min_length=1)
    note: str = ""


class TeamIn(BaseModel):
    on_call: str = Field(min_length=1)
    allowed_scopes: list[str] = Field(default_factory=list)


@app.put("/v1/catalogs/tools/{name}")
def upsert_tool(
    name: str,
    body: ToolIn,
    principal: PrincipalDep,
    tenant: str | None = Query(default=None),
):
    require_role(principal, "publisher", "security")
    target = _catalog_tenant(principal, tenant)
    store.upsert_tool(target, name, body.owner, body.description)
    store.insert_audit(
        actor=principal.actor,
        action="catalog.tool.upsert",
        object_type="tool",
        object_id=name,
        detail={"owner": body.owner, "tenant": target},
    )
    return {
        "tenant": target,
        "name": name,
        "owner": body.owner,
        "description": body.description,
    }


@app.put("/v1/catalogs/models/{name}")
def upsert_model(
    name: str,
    body: ModelIn,
    principal: PrincipalDep,
    tenant: str | None = Query(default=None),
):
    require_role(principal, "publisher", "security")
    target = _catalog_tenant(principal, tenant)
    store.upsert_model(target, name, body.provider, body.note)
    store.insert_audit(
        actor=principal.actor,
        action="catalog.model.upsert",
        object_type="model",
        object_id=name,
        detail={"provider": body.provider, "tenant": target},
    )
    return {"tenant": target, "name": name, "provider": body.provider, "note": body.note}


@app.put("/v1/catalogs/teams/{name}")
def upsert_team(
    name: str,
    body: TeamIn,
    principal: PrincipalDep,
    tenant: str | None = Query(default=None),
):
    require_role(principal, "publisher", "security")
    target = _catalog_tenant(principal, tenant)
    store.upsert_team(target, name, body.on_call, body.allowed_scopes)
    store.insert_audit(
        actor=principal.actor,
        action="catalog.team.upsert",
        object_type="team",
        object_id=name,
        detail={"on_call": body.on_call, "scopes": body.allowed_scopes, "tenant": target},
    )
    return {
        "tenant": target,
        "name": name,
        "on_call": body.on_call,
        "allowed_scopes": body.allowed_scopes,
    }


@app.get("/v1/catalogs/tools")
def get_tools(principal: PrincipalDep, tenant: str | None = Query(default=None)):
    require_role(principal, "publisher", "security")
    return {"tools": store.list_tools(_catalog_tenant(principal, tenant))}


@app.get("/v1/catalogs/models")
def get_models(principal: PrincipalDep, tenant: str | None = Query(default=None)):
    require_role(principal, "publisher", "security")
    return {"models": store.list_models(_catalog_tenant(principal, tenant))}


@app.get("/v1/catalogs/teams")
def get_teams(principal: PrincipalDep, tenant: str | None = Query(default=None)):
    require_role(principal, "publisher", "security")
    return {"teams": store.list_teams(_catalog_tenant(principal, tenant))}


class PolicyIn(BaseModel):
    rules: dict[str, Any]


@app.put("/v1/policies/{name}")
def upsert_policy(
    name: str,
    body: PolicyIn,
    principal: PrincipalDep,
    tenant: str | None = Query(default=None),
):
    require_role(principal, "security")
    target = _catalog_tenant(principal, tenant)
    return service.upsert_policy(tenant=target, name=name, rules=body.rules, actor=principal.actor)


@app.get("/v1/policies")
def list_policies(principal: PrincipalDep, tenant: str | None = Query(default=None)):
    require_role(principal, "security")
    return {"policies": service.list_policies(_catalog_tenant(principal, tenant))}


class WebhookIn(BaseModel):
    url: str = Field(min_length=1)
    secret: str = Field(min_length=16)
    events: list[str] = Field(default_factory=list)
    active: bool = True


@app.put("/v1/webhooks/{name}")
def upsert_webhook(
    name: str,
    body: WebhookIn,
    principal: PrincipalDep,
    tenant: str | None = Query(default=None),
):
    require_role(principal, "security")
    target = _catalog_tenant(principal, tenant)
    return service.upsert_webhook(
        tenant=target,
        name=name,
        url=body.url,
        secret=body.secret,
        events=body.events,
        active=body.active,
        actor=principal.actor,
    )


@app.get("/v1/webhooks")
def list_webhooks(principal: PrincipalDep, tenant: str | None = Query(default=None)):
    require_role(principal, "security")
    return {"webhooks": service.list_webhooks(_catalog_tenant(principal, tenant))}


@app.get("/v1/catalogs/{kind}/{name}/impact")
def catalog_impact(
    kind: str,
    name: str,
    principal: PrincipalDep,
    tenant: str | None = Query(default=None),
):
    """Etki analizi: bu araç/model aktif sürümlerde nerede kullanılıyor?"""
    require_role(principal, "publisher", "security")
    if kind not in ("tools", "models"):
        raise RegistryError("unknown catalogue kind", status=404, code="unknown_catalog")
    target = _catalog_tenant(principal, tenant)
    return {
        "kind": kind,
        "name": name,
        "tenant": target,
        "agents": store.agent_versions_using(kind, name, target),
    }


@app.get("/metrics")
def metrics(principal: PrincipalDep):
    """Prometheus metin biçimi. Toplamlar kiracı kapsamlıdır (security rolü)."""
    require_role(principal, "security")
    tenants = store.list_tenants() if "*" in principal.tenants else principal.tenants
    lines = [
        "# HELP agent_registry_agents_total Registered agents",
        "# TYPE agent_registry_agents_total gauge",
        "# HELP agent_registry_versions_total Versions by state",
        "# TYPE agent_registry_versions_total gauge",
        "# HELP agent_registry_deployments_total Active deployments by env",
        "# TYPE agent_registry_deployments_total gauge",
        "# HELP agent_registry_stale_active_versions Versions active for more than 90 days",
        "# TYPE agent_registry_stale_active_versions gauge",
        "# HELP agent_registry_blocked_versions_total Blocked versions",
        "# TYPE agent_registry_blocked_versions_total gauge",
        "# HELP agent_registry_resolves_total Resolve calls by env",
        "# TYPE agent_registry_resolves_total counter",
        "# HELP agent_registry_attestations_total Runtime attestations in the last 24h",
        "# TYPE agent_registry_attestations_total gauge",
        "# HELP agent_registry_runtime_coverage_ratio "
        "Share of active deployments attested in the last 24h",
        "# TYPE agent_registry_runtime_coverage_ratio gauge",
    ]
    for tenant in tenants or [None]:
        snap = store.metrics_snapshot(tenant)
        label = f'tenant="{tenant}"' if tenant else ""
        for state, count in sorted(snap["versions"].items()):
            lines.append(
                f'agent_registry_versions_total{{state="{state}",{label}}} {count}'
                if label
                else f'agent_registry_versions_total{{state="{state}"}} {count}'
            )
        for env, count in sorted(snap["deployments"].items()):
            lines.append(
                f'agent_registry_deployments_total{{env="{env}",{label}}} {count}'
                if label
                else f'agent_registry_deployments_total{{env="{env}"}} {count}'
            )
        if tenant:
            lines.append(f"agent_registry_agents_total{{{label}}} {snap['agents']}")
            lines.append(f"agent_registry_stale_active_versions{{{label}}} {snap['stale_active']}")
            lines.append(f"agent_registry_blocked_versions_total{{{label}}} {snap['blocked']}")
        else:
            lines.append(f"agent_registry_agents_total {snap['agents']}")
            lines.append(f"agent_registry_stale_active_versions {snap['stale_active']}")
            lines.append(f"agent_registry_blocked_versions_total {snap['blocked']}")

        resolves = store.resolve_counts(tenant)
        for env, count in sorted(resolves.items()):
            suffix = f'env="{env}",{label}' if label else f'env="{env}"'
            lines.append(f"agent_registry_resolves_total{{{suffix}}} {count}")

        coverage = store.coverage_snapshot(tenant)
        if tenant:
            lines.append(f"agent_registry_attestations_total{{{label}}} {coverage['attestations']}")
            lines.append(
                f"agent_registry_runtime_coverage_ratio{{{label}}} {coverage['coverage_ratio']:.4f}"
            )
        else:
            lines.append(f"agent_registry_attestations_total {coverage['attestations']}")
            lines.append(f"agent_registry_runtime_coverage_ratio {coverage['coverage_ratio']:.4f}")
    return PlainTextResponse("\n".join(lines) + "\n")


@app.get("/v1/export/audit")
def export_audit(
    principal: PrincipalDep,
    tenant: str | None = Query(default=None),
    since: Annotated[datetime | None, Query()] = None,
    until: Annotated[datetime | None, Query()] = None,
    limit: int = Query(default=10_000, ge=1, le=50_000),
):
    """Uyum dışa aktarımı: JSONL; kayıtlar silinmez."""
    require_role(principal, "security")
    for value in (since, until):
        if value is not None and value.tzinfo is None:
            raise RegistryError(
                "timestamps must include a timezone",
                status=422,
                code="invalid_timestamp",
            )
    target = _catalog_tenant(principal, tenant)
    rows = store.audit_export(target, since=since, until=until, limit=limit)
    body = "\n".join(json.dumps(row, ensure_ascii=False, default=str) for row in rows)
    return PlainTextResponse(
        body + ("\n" if body else ""),
        media_type="application/x-ndjson",
        headers={"Content-Disposition": 'attachment; filename="audit.jsonl"'},
    )


@app.get("/v1/audit")
def audit(
    principal: PrincipalDep,
    object_type: str | None = Query(default=None),
    object_id: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    before_id: int | None = Query(default=None, ge=1),
    since: Annotated[datetime | None, Query()] = None,
    until: Annotated[datetime | None, Query()] = None,
):
    require_role(principal, "security")
    for value in (since, until):
        if value is not None and value.tzinfo is None:
            raise RegistryError(
                "timestamps must include a timezone",
                status=422,
                code="invalid_timestamp",
            )
    events = store.audit_events(
        object_type,
        object_id,
        limit,
        before_id=before_id,
        since=since,
        until=until,
    )
    next_before_id = events[-1]["id"] if len(events) == limit else None
    return {"events": events, "next_before_id": next_before_id}
