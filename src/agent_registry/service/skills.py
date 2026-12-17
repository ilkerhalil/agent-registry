"""Beceri iş kuralları: ad biçimi, kapsam biçimi, denetim izi.

Beceri kaydı bir *onay* sayılır: katalogda duran bir beceri, adı ve kapsamlarıyla birlikte
sahiplenilmiş demektir. Kapı bu satıra bakar; satır yoksa manifest düşer.
"""

from __future__ import annotations

import re

from .. import store
from .common import RegistryError

NAME_RE = re.compile(r"^[a-z][a-z0-9-]{2,62}$")
SCOPE_RE = re.compile(r"^[a-z][a-z0-9_-]*:[a-z*]+$")


def _clean_scopes(scopes: list[str]) -> list[str]:
    cleaned: list[str] = []
    for scope in scopes:
        if not SCOPE_RE.match(scope):
            raise RegistryError(
                f"invalid scope {scope!r}; expected domain:right, e.g. 'claims:read'",
                status=422,
                code="invalid_scope",
            )
        if scope not in cleaned:
            cleaned.append(scope)
    return cleaned


def upsert_skill(
    tenant: str,
    name: str,
    *,
    owner: str,
    description: str,
    required_scopes: list[str],
    actor: str,
) -> dict:
    if not NAME_RE.match(name):
        raise RegistryError(
            f"invalid skill name {name!r}; expected ^[a-z][a-z0-9-]{{2,62}}$",
            status=422,
            code="invalid_skill_name",
        )
    scopes = _clean_scopes(required_scopes)
    row = store.upsert_skill(
        tenant,
        name,
        owner,
        description=description,
        required_scopes=scopes,
        approved_by=actor,
    )
    store.insert_audit(
        actor=actor,
        action="catalog.skill.upsert",
        object_type="skill",
        object_id=f"{tenant}/{name}",
        detail={
            "tenant": tenant,
            "owner": owner,
            "required_scopes": scopes,
        },
    )
    return row


def delete_skill(tenant: str, name: str, *, actor: str) -> dict:
    if not store.delete_skill(tenant, name):
        raise RegistryError(f"skill {name!r} is not registered", status=404, code="skill_not_found")
    store.insert_audit(
        actor=actor,
        action="catalog.skill.delete",
        object_type="skill",
        object_id=f"{tenant}/{name}",
        detail={"tenant": tenant},
    )
    return {"tenant": tenant, "name": name, "deleted": True}


def skills(tenant: str) -> dict:
    return {"skills": store.list_skills(tenant)}


def skill_detail(tenant: str, name: str) -> dict:
    row = store.get_skill(tenant, name)
    if row is None:
        raise RegistryError(f"skill {name!r} is not registered", status=404, code="skill_not_found")
    return {**row, "agents": store.agents_using_skill(name, tenant)}
