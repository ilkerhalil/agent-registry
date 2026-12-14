"""Okuma tarafı: bir ajanın ne olduğunu tek çağrıda anlatan servis.

UI ve CLI aynı soruyu soruyor: "bu ajan şu an ne durumda?" Cevap tek yerden gelsin diye burada
toplanıyor — sürümler, dağıtımlar, terfi geçmişi ve dondurma durumu ayrı ayrı çağrılıp
birleştirilmiyor.
"""

from __future__ import annotations

from typing import Any

from .. import store
from .common import RegistryError


def _agent_or_404(tenant: str, name: str) -> dict:
    agent = store.get_agent(tenant=tenant, name=name)
    if agent is None:
        raise RegistryError(f"agent {tenant}/{name} not found", status=404, code="agent_not_found")
    return agent


def _freeze_of(tenant: str, name: str) -> dict[str, Any]:
    state = store.freeze_state(tenant=tenant, name=name)
    tenant_state = store.freeze_state(tenant=tenant, name="*")
    frozen = bool(state and state["frozen"])
    tenant_frozen = bool(tenant_state and tenant_state["frozen"])
    return {
        "frozen": frozen or tenant_frozen,
        "scope": "tenant" if tenant_frozen else ("agent" if frozen else None),
        "reason": (state or tenant_state or {}).get("reason"),
        "since": (state or tenant_state or {}).get("ts"),
        "by": (state or tenant_state or {}).get("actor"),
    }


def agent_detail(*, tenant: str, name: str) -> dict[str, Any]:
    agent = _agent_or_404(tenant, name)
    active = store.get_active_version(agent["id"])
    versions = store.list_versions(agent["id"])
    deployments = store.list_deployments(agent["id"])

    manifest = (active or {}).get("manifest_json") or {}
    eval_result = (active or {}).get("eval_result") or {}
    return {
        "agent": {
            "name": agent["name"],
            "tenant": agent["tenant"],
            "owner_team": agent["owner_team"],
            "purpose": agent["purpose"],
            "retired_at": agent["retired_at"],
            "created_at": agent.get("created_at"),
        },
        "active": {
            "semver": (active or {}).get("semver"),
            "manifest_hash": (active or {}).get("manifest_hash"),
            "since": (active or {}).get("created_at"),
            "data_scopes": manifest.get("data_scopes", []),
            "tools": manifest.get("tools", []),
            "model": (manifest.get("model_policy") or {}).get("primary"),
            "criticality": manifest.get("criticality"),
            "success_rate": eval_result.get("success_rate"),
        },
        "counts": {
            "versions": len(versions),
            "active_versions": sum(1 for v in versions if v["state"] == "active"),
            "deployments": sum(1 for d in deployments if d["status"] == "active"),
            "retired_versions": sum(1 for v in versions if v["state"] == "retired"),
        },
        "freeze": _freeze_of(tenant, name),
    }


def agent_versions(*, tenant: str, name: str) -> dict[str, Any]:
    agent = _agent_or_404(tenant, name)
    rows = []
    for row in store.list_versions(agent["id"]):
        eval_result = row.get("eval_result") or {}
        rows.append(
            {
                "semver": row["semver"],
                "state": row["state"],
                "manifest_hash": row["manifest_hash"],
                "created_at": row.get("created_at"),
                "git_commit": row.get("git_commit"),
                "eval_suite": row.get("eval_suite"),
                "success_rate": eval_result.get("success_rate"),
                "total_cases": eval_result.get("total_cases"),
                "has_artifact": bool(row.get("eval_artifact")),
            }
        )
    rows.reverse()
    return {"tenant": tenant, "name": name, "versions": rows, "count": len(rows)}


def agent_deployments(*, tenant: str, name: str) -> dict[str, Any]:
    agent = _agent_or_404(tenant, name)
    rows = store.list_deployments(agent["id"])
    return {
        "tenant": tenant,
        "name": name,
        "deployments": rows,
        "active": [row for row in rows if row["status"] == "active"],
    }


def agent_promotions(*, tenant: str, name: str, limit: int = 50) -> dict[str, Any]:
    agent = _agent_or_404(tenant, name)
    rows = store.list_promotions(agent["id"], limit=limit)
    return {"tenant": tenant, "name": name, "promotions": rows, "count": len(rows)}
