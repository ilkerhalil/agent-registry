"""MCP sunucusu iş kuralları.

Registry bir aracı onaylarken "hangi sunucudan geliyor" sorusunu cevaplayabilmeli; bugüne
kadar bu yalnız runner'ın kilidinde duruyordu. Sunucu kaydı, aracın bağlandığı yeri ve
parmak izini denetim izine taşır.
"""

from __future__ import annotations

from .. import store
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


def servers(tenant: str) -> dict:
    return {"servers": store.list_servers(tenant)}


def server_detail(tenant: str, name: str) -> dict:
    row = store.get_server(tenant, name)
    if row is None:
        raise RegistryError(
            f"server {name!r} is not registered", status=404, code="server_not_found"
        )
    return {**row, "tools": store.tools_of_server(tenant, name)}
