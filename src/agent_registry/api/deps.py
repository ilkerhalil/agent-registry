"""Ortak bağımlılıklar: kimlik ve katalog tenant hedefi."""

from typing import Annotated

from fastapi import Depends, Header, Request

from ..auth import (
    AuthError,
    Principal,
    authenticate,
    principal_from_client_cert,
    require_tenant,
)
from ..config import get_settings


def _principal(
    request: Request,
    authorization: str | None = Header(default=None),
    x_client_cert_subject: str | None = Header(default=None),
    x_client_cert_roles: str | None = Header(default=None),
    x_client_cert_tenants: str | None = Header(default=None),
) -> Principal:
    if authorization and authorization.startswith("Bearer "):
        principal = authenticate(authorization.removeprefix("Bearer ").strip())
        request.state.principal = principal  # hata yolu karar kaydında aktörü taşır
        return principal
    if x_client_cert_subject and get_settings().trust_client_cert_header:
        principal = principal_from_client_cert(
            x_client_cert_subject,
            x_client_cert_roles or "",
            x_client_cert_tenants or "",
        )
        request.state.principal = principal
        return principal
    raise AuthError("Bearer API key required")


PrincipalDep = Annotated[Principal, Depends(_principal)]


def list_tenant(principal: Principal, tenant: str | None) -> str | None:
    """Liste okumalarında kiracı süzgeci; `None` = tüm kiracılar (yalnız wildcard anahtar).

    Açık tenant verilmişse o; verilmemişse tek kiracılı anahtarın kiracısı; wildcard için None.
    Birden çok kiracısı olan ama wildcard olmayan anahtar tenant söylemeden listeleyemez —
    aksi hâlde `tenant=None` "hepsi" anlamına gelir ve kiracı sınırı sessizce aşılır.
    """
    if tenant:
        require_tenant(principal, tenant)
        return tenant
    if "*" in principal.tenants:
        return None
    if len(principal.tenants) == 1:
        return next(iter(principal.tenants))
    raise AuthError("tenant parametresi gerekli", status=400, code="tenant_required")


def catalog_tenant(principal: Principal, tenant: str | None) -> str:
    """Yazma/okuma hedefi: açık tenant, yoksa anahtarın tek kiracısı, o da yoksa global."""
    if tenant:
        require_tenant(principal, tenant)
        return tenant
    if "*" in principal.tenants:
        return "*"
    if len(principal.tenants) == 1:
        return next(iter(principal.tenants))
    raise AuthError("tenant parametresi gerekli", status=400, code="tenant_required")
