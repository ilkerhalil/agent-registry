"""MCP sunucusu iş kuralları.

Registry bir aracı onaylarken "hangi sunucudan geliyor" sorusunu cevaplayabilmeli; bugüne
kadar bu yalnız runner'ın kilidinde duruyordu. Sunucu kaydı, aracın bağlandığı yeri ve
parmak izini denetim izine taşır.
"""

from __future__ import annotations

from .. import store
from .catalogs import load_catalog_data
from .common import RegistryError


def upsert_server(
    tenant: str,
    name: str,
    *,
    transport: str,
    endpoint: str,
    fingerprint: str | None,
    actor: str,
) -> dict:
    if transport not in ("stdio", "http"):
        raise RegistryError(
            f"unknown transport {transport!r}; expected 'stdio' or 'http'",
            status=422,
            code="unknown_transport",
        )
    row = store.upsert_server(
        tenant,
        name,
        transport,
        endpoint,
        fingerprint=fingerprint,
        approved_by=actor,
    )
    store.insert_audit(
        actor=actor,
        action="catalog.server.upsert",
        object_type="mcp_server",
        object_id=f"{tenant}/{name}",
        detail={
            "tenant": tenant,
            "transport": transport,
            "endpoint": endpoint,
            "fingerprint": fingerprint,
        },
    )
    return row


def revoke_server(tenant: str, name: str, *, actor: str) -> dict:
    if not store.revoke_server(tenant, name):
        raise RegistryError(
            f"server {name!r} is not registered", status=404, code="server_not_found"
        )
    store.insert_audit(
        actor=actor,
        action="catalog.server.revoke",
        object_type="mcp_server",
        object_id=f"{tenant}/{name}",
        detail={"tenant": tenant},
    )
    return {"tenant": tenant, "name": name, "status": "revoked"}


def _tools_on_server(tenant: str, name: str) -> list[dict]:
    return sorted(
        (
            {
                "name": tool["name"],
                "owner": tool.get("owner"),
                "tenant": tool.get("tenant"),
                "schema_hash": tool.get("schema_hash"),
            }
            for tool in load_catalog_data(tenant)["tools"]["tools"]
            if tool.get("server") == name
        ),
        key=lambda tool: tool["name"],
    )


def servers(tenant: str) -> dict:
    """Etkin sunucu kataloğu: sürümlenmiş dosya + registry kayıtları.

    Dosya girdilerinin `source` alanı `catalog` olur; registry'nin kaynak alanı
    (`manual`/`federation`) korunur. `tools` sayısı etkin araç kataloğundan gelir.
    """
    db_rows = store.list_servers(tenant)
    db_names = {row["name"] for row in db_rows}
    effective = load_catalog_data(tenant)
    rows: list[dict] = []
    for entry in effective["servers"]["servers"]:
        row = dict(entry)
        if row["name"] in db_names:
            row["source"] = row.get("source") or "manual"
        else:
            row["source"] = "catalog"
        row["tools"] = sum(
            1 for tool in effective["tools"]["tools"] if tool.get("server") == row["name"]
        )
        rows.append(row)
    return {"servers": rows}


def server_detail(tenant: str, name: str) -> dict:
    row = store.get_server(tenant, name)
    if row is None:
        merged = next((s for s in servers(tenant)["servers"] if s["name"] == name), None)
        if merged is None:
            raise RegistryError(
                f"server {name!r} is not registered", status=404, code="server_not_found"
            )
        return {**merged, "tools": _tools_on_server(tenant, name)}
    return {**row, "tools": _tools_on_server(tenant, name), "source": row.get("source") or "manual"}
