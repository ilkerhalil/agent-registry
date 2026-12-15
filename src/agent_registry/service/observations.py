"""MCP şema gözlemleri: canlı sunucunun sunduğu şema, onaylanan şemadan ayrıldı mı?

Onay (`tool_catalog.schema_hash`) yayıncının kararı; gözlem runtime'ın gördüğü gerçek.
İkisi ayrıştığında bunun tek kanıtı bir sonraki `mcp.lock.json` yazımı olmamalı: gözlem
buraya yazılır, drift audit olayı üretir ve arayüzde rozet olarak görünür.
"""

from __future__ import annotations

from .. import store
from .common import RegistryError


def record_observation(
    tenant: str,
    tool: str,
    schema_hash: str,
    *,
    actor: str,
    server: str | None = None,
    fingerprint: str | None = None,
) -> dict:
    entry = store.get_tool(tenant, tool)
    if entry is None:
        raise RegistryError(
            f"tool {tool!r} is not in the catalog", status=404, code="tool_not_found"
        )

    approved = entry.get("schema_hash")
    drifted = bool(approved) and approved != schema_hash
    observation = store.insert_tool_observation(
        tenant,
        tool,
        schema_hash,
        server=server,
        fingerprint=fingerprint,
        observed_by=actor,
    )

    detail = {
        "tenant": tenant,
        "approved_hash": approved,
        "observed_hash": schema_hash,
        "server": server,
        "fingerprint": fingerprint,
    }
    store.insert_audit(
        actor=actor,
        action="tool.schema_observed",
        object_type="tool",
        object_id=f"{tenant}/{tool}",
        detail={**detail, "drifted": drifted},
    )
    if drifted:
        store.insert_audit(
            actor=actor,
            action="tool.schema_drift",
            object_type="tool",
            object_id=f"{tenant}/{tool}",
            before_hash=approved,
            after_hash=schema_hash,
            detail={**detail, "drifted": True},
        )

    return {
        "tool": tool,
        "tenant": tenant,
        "observed": observation,
        "approved_hash": approved,
        "approved": approved == schema_hash if approved else None,
        "drifted": drifted,
    }


def observations(tenant: str, tool: str, limit: int = 20) -> dict:
    entry = store.get_tool(tenant, tool)
    if entry is None:
        raise RegistryError(
            f"tool {tool!r} is not in the catalog", status=404, code="tool_not_found"
        )
    rows = store.tool_observations(tenant, tool, limit)
    approved = entry.get("schema_hash")
    latest = rows[0]["schema_hash"] if rows else None
    return {
        "tool": tool,
        "tenant": tenant,
        "approved_hash": approved,
        "observed_hash": latest,
        "drifted": bool(approved and latest and approved != latest),
        "observations": rows,
    }
