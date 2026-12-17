"""Kimlik doğrulama: Bearer API anahtarları, OIDC ve güvenilen proxy mTLS.

API anahtarları `REGISTRY_API_KEYS` ortam değişkeninden JSON olarak okunur.
OIDC için `OIDC_ISSUER`/`OIDC_AUDIENCE` ve `OIDC_JWKS_URL` veya `OIDC_HS256_SECRET`
tanımlanır; token `sub`, `roles`, `tenants` taleplerinden `Principal` üretir.

Proxy mTLS yalnız `TRUST_CLIENT_CERT_HEADER=true` iken ve TLS sonlandırıcı
başlıkları üzerine yazdığında güvenlidir; aksi hâlde istemci bu başlıkları taklit
edebilir.
"""

import hashlib
import hmac
from dataclasses import dataclass
from functools import lru_cache

import jwt

from .config import get_settings

ROLES = frozenset({"runtime", "publisher", "security"})


@dataclass(frozen=True)
class Principal:
    actor: str
    roles: frozenset[str]
    tenants: frozenset[str]

    def has_role(self, *roles: str) -> bool:
        return bool(self.roles & set(roles))

    def allows_tenant(self, tenant: str) -> bool:
        return "*" in self.tenants or tenant in self.tenants


class AuthError(Exception):
    def __init__(self, message: str, status: int = 401, code: str = "unauthorized"):
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code


def _digest(value: str) -> bytes:
    return hashlib.sha256(value.encode("utf-8")).digest()


def _from_api_keys(token: str, keys) -> Principal | None:
    presented = _digest(token)
    for raw_key, spec in keys.items():
        if hmac.compare_digest(presented, _digest(raw_key)):
            return Principal(
                actor=spec.actor,
                roles=frozenset(spec.roles),
                tenants=frozenset(spec.tenants),
            )
    return None


@lru_cache
def _jwks_client(url: str, ttl: float, timeout: float) -> jwt.PyJWKClient:
    # Anahtar kümesi TTL kadar önbellekte: IdP her token için çağrılmaz, ama anahtar döndüğünde
    # eski anahtarla doğrulama yapılmaz (kid bulunamayınca PyJWT kümeyi tazeler).
    return jwt.PyJWKClient(url, cache_keys=True, lifespan=ttl, timeout=timeout)


def _claim(claims: dict, path: str):
    """`realm_access.roles` gibi nokta yollu talepleri okur; yoksa None."""
    value = claims
    for part in path.split("."):
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return value


def _known_roles(claims: dict, path: str = "roles") -> frozenset[str]:
    raw = _claim(claims, path) or []
    if isinstance(raw, str):
        raw = [raw]
    return frozenset(str(role) for role in raw) & ROLES


def _from_oidc(token: str) -> Principal:
    settings = get_settings()
    if not settings.oidc_hs256_secret and not settings.oidc_jwks_url:
        raise AuthError(
            "OIDC is misconfigured: set OIDC_HS256_SECRET or OIDC_JWKS_URL",
            status=503,
            code="auth_unconfigured",
        )
    if settings.oidc_hs256_secret:
        key = settings.oidc_hs256_secret
        algorithms = ["HS256"]
    else:
        key = (
            _jwks_client(settings.oidc_jwks_url, settings.oidc_jwks_ttl, settings.oidc_jwks_timeout)
            .get_signing_key_from_jwt(token)
            .key
        )
        algorithms = ["RS256", "ES256"]

    try:
        claims = jwt.decode(
            token,
            key,
            algorithms=algorithms,
            audience=settings.oidc_audience,
            issuer=settings.oidc_issuer,
            options={"require": ["exp", "sub"]},
        )
    except jwt.PyJWTError as exc:
        raise AuthError(f"invalid token: {exc}", status=401, code="invalid_token") from exc

    roles = _known_roles(claims, settings.oidc_roles_claim)
    if not roles:
        raise AuthError(
            f"token carries no known role in claim {settings.oidc_roles_claim!r}",
            status=403,
            code="forbidden",
        )
    tenants = _claim(claims, settings.oidc_tenants_claim) or []
    if isinstance(tenants, str):
        tenants = [tenants]
    tenants = {str(tenant) for tenant in tenants}
    if not tenants:
        raise AuthError("token carries no tenant claim", status=403, code="forbidden_tenant")
    return Principal(actor=str(claims["sub"]), roles=roles, tenants=frozenset(tenants))


def authenticate(token: str) -> Principal:
    """Sunulan token'ı API anahtarlarına, sonra OIDC'ye karşı doğrular (fail-closed)."""
    settings = get_settings()
    if settings.api_keys:
        principal = _from_api_keys(token, settings.api_keys)
        if principal is not None:
            return principal
    if settings.oidc_enabled:
        return _from_oidc(token)
    if not settings.api_keys:
        raise AuthError(
            "authentication is not configured (REGISTRY_API_KEYS or OIDC)",
            status=503,
            code="auth_unconfigured",
        )
    raise AuthError("invalid or missing API key")


def principal_from_client_cert(subject: str, roles: str, tenants: str) -> Principal:
    """TLS sonlandırıcının doğruladığı istemci sertifikası başlıklarından Principal."""
    if not get_settings().trust_client_cert_header:
        raise AuthError(
            "client certificate authentication is not enabled",
            status=503,
            code="auth_unconfigured",
        )
    parsed_roles = frozenset(role.strip() for role in roles.split(",") if role.strip()) & ROLES
    if not parsed_roles:
        raise AuthError("client certificate carries no known role", status=403, code="forbidden")
    parsed_tenants = frozenset(tenant.strip() for tenant in tenants.split(",") if tenant.strip())
    if not parsed_tenants:
        raise AuthError(
            "client certificate carries no tenant claim", status=403, code="forbidden_tenant"
        )
    return Principal(actor=subject or "mtls-client", roles=parsed_roles, tenants=parsed_tenants)


def require_role(principal: Principal, *roles: str) -> None:
    if not principal.has_role(*roles):
        raise AuthError(
            f"not allowed for this key (required role: {', '.join(roles)})",
            status=403,
            code="forbidden",
        )


def require_tenant(principal: Principal, tenant: str) -> None:
    if not principal.allows_tenant(tenant):
        raise AuthError(f"no access to tenant {tenant}", status=403, code="forbidden_tenant")
