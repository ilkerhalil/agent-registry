"""Reddi geri okunabilir bir karar kaydına dönüştürür.

Kayıt yazımı **en iyi çaba**dır: kaydı düşürememek reddi değiştirmez. Bu yüzden
hata yutulur ve yalnız log'a yazılır; kullanıcıya dönen gövde her zaman `code`'u taşır.
"""

from __future__ import annotations

import logging
import secrets
from typing import Any

from fastapi.encoders import jsonable_encoder

from . import store

log = logging.getLogger("agent_registry.decisions")


def new_decision_id() -> str:
    return "dec_" + secrets.token_hex(12)


def record_refusal(
    *,
    request,
    status: int,
    code: str,
    message: str,
    detail: dict | None = None,
) -> str | None:
    """Reddi kaydeder ve `decision_id` döner; yazamazsa None (gövde yine döner)."""
    state: Any = getattr(request, "state", None)
    principal = getattr(state, "principal", None)
    tenant = getattr(principal, "tenants", ())
    path_tenant = request.path_params.get("tenant")
    resolved_tenant = path_tenant or (next(iter(tenant)) if len(tenant) == 1 else None)
    decision_id = new_decision_id()
    client = getattr(request, "client", None)
    try:
        store.insert_decision(
            decision_id=decision_id,
            actor=getattr(principal, "actor", None) or "anonymous",
            tenant=resolved_tenant,
            method=request.method,
            path=request.url.path,
            status=status,
            code=code,
            message=message,
            detail=jsonable_encoder(detail) if detail is not None else None,
            request_id=getattr(state, "request_id", None),
            source_ip=getattr(client, "host", None),
        )
    except Exception:  # noqa: BLE001 — kayıt kaybı reddin kendisini engellemez
        log.warning("decision record could not be written", exc_info=True)
        return None
    return decision_id
