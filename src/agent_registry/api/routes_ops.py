"""Operasyon uçları: Prometheus metrikleri, audit ve dışa aktarım."""

import json
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query
from fastapi.responses import PlainTextResponse

from .. import service, store
from ..auth import require_role
from ..service import RegistryError
from .deps import PrincipalDep, catalog_tenant, list_tenant

router = APIRouter()


@router.get("/metrics")
def metrics(principal: PrincipalDep):
    """Prometheus metin biçimi. Toplamlar kiracı kapsamlıdır (security rolü)."""
    require_role(principal, "security")
    tenants: list[str | None] = (
        list(store.list_tenants()) if "*" in principal.tenants else list(principal.tenants)
    )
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
        "# HELP agent_registry_region_failovers_total Resolves served by another region",
        "# TYPE agent_registry_region_failovers_total gauge",
        "# HELP agent_registry_attestation_outcomes_total Runs by outcome in the last 24h",
        "# TYPE agent_registry_attestation_outcomes_total gauge",
        "# HELP agent_registry_attestations_total Runtime attestations in the last 24h",
        "# TYPE agent_registry_attestations_total gauge",
        "# HELP agent_registry_runtime_coverage_ratio "
        "Share of active deployments attested in the last 24h",
        "# TYPE agent_registry_runtime_coverage_ratio gauge",
    ]
    for tenant in tenants or [None]:  # noqa: PLC0206 - boş liste global satır üretir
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

        for route_name, count in sorted(store.failover_counts(tenant).items()):
            requested, served = route_name.split("->", 1)
            suffix = (
                f'from="{requested}",to="{served}",{label}'
                if label
                else f'from="{requested}",to="{served}"'
            )
            lines.append(f"agent_registry_region_failovers_total{{{suffix}}} {count}")

        for outcome, count in sorted(store.attestation_outcomes(tenant).items()):
            suffix = f'outcome="{outcome}",{label}' if label else f'outcome="{outcome}"'
            lines.append(f"agent_registry_attestation_outcomes_total{{{suffix}}} {count}")
    return PlainTextResponse("\n".join(lines) + "\n")


@router.get("/v1/export/audit")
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
    target = catalog_tenant(principal, tenant)
    rows = store.audit_export(target, since=since, until=until, limit=limit)
    body = "\n".join(json.dumps(row, ensure_ascii=False, default=str) for row in rows)
    return PlainTextResponse(
        body + ("\n" if body else ""),
        media_type="application/x-ndjson",
        headers={"Content-Disposition": 'attachment; filename="audit.jsonl"'},
    )


@router.get("/v1/audit")
def audit(
    principal: PrincipalDep,
    tenant: str | None = Query(default=None),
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
        tenant=list_tenant(principal, tenant),
    )
    next_before_id = events[-1]["id"] if len(events) == limit else None
    return {"events": events, "next_before_id": next_before_id}


@router.get("/v1/transparency/root")
def transparency_root(principal: PrincipalDep):
    """Denetim izinin Merkle kökü, registry anahtarıyla imzalı (security rolü)."""
    require_role(principal, "security")
    return service.transparency_root()


@router.get("/v1/transparency/proof")
def transparency_proof(
    principal: PrincipalDep,
    audit_id: Annotated[int, Query(ge=1)],
):
    """Bir audit satırının ağaca dahil olduğunu kanıtlar (security rolü)."""
    require_role(principal, "security")
    return service.transparency_proof(audit_id)


@router.get("/v1/transparency/consistency")
def transparency_consistency(
    principal: PrincipalDep,
    from_size: Annotated[int, Query(ge=1)],
):
    """`from_size` kökünün bugünkü kökün ön eki olduğunu kanıtlar (security rolü)."""
    require_role(principal, "security")
    return service.transparency_consistency(from_size)
