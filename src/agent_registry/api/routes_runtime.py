"""Çalışma zamanı uçları: resolve, attestation ve grant doğrulama."""

from fastapi import APIRouter, Query, Request

from .. import service
from ..auth import AuthError, require_role, require_tenant
from ..config import get_settings
from ..grants import GrantError, verify_grant
from ..signers import get_grant_signer, grant_jwks
from .deps import PrincipalDep
from .schemas import AttestIn, GrantVerifyIn, SubjectType

router = APIRouter()


@router.get("/v1/agents/{tenant}/{name}/resolve")
def resolve(
    request: Request,
    tenant: str,
    name: str,
    principal: PrincipalDep,
    env: str = Query(default="prod"),
    region: str = Query(default="default"),
    routing_key: str | None = Query(default=None),
    subject_type: SubjectType | None = Query(default=None),  # noqa: B008
    subject: str | None = Query(default=None, min_length=1, max_length=200),  # noqa: B008
):
    require_role(principal, "runtime", "publisher")
    require_tenant(principal, tenant)
    if "token" in request.query_params:
        raise service.RegistryError(
            "a token is never accepted or stored; send the subject alias only",
            status=422,
            code="token_not_accepted",
        )
    if (subject is None) != (subject_type is None):
        raise service.RegistryError(
            "subject and subject_type must be sent together",
            status=422,
            code="subject_pair_incomplete",
        )
    return service.resolve(
        tenant=tenant,
        name=name,
        env=env,
        region=region,
        routing_key=routing_key,
        actor=principal.actor,
        subject_type=subject_type,
        subject=subject,
    )


@router.post("/v1/agents/{tenant}/{name}/attest")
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
        outcome=body.outcome,
        error_code=body.error_code,
        cost_usd=body.cost_usd,
        subject_type=body.subject_type,
        subject=body.subject,
    )


@router.get("/v1/keys")
def keys(principal: PrincipalDep):
    """Grant public key'leri (JWKS); araçlar imzalama sırrı taşımadan doğrular."""
    require_role(principal, "runtime", "security")
    return grant_jwks(get_settings())


@router.post("/v1/grants/verify")
def verify_grant_endpoint(body: GrantVerifyIn, principal: PrincipalDep):
    """Araçlar imzalama anahtarını taşımadan grant'ı registry'ye doğrulatabilir."""
    require_role(principal, "runtime", "security")
    try:
        payload = verify_grant(body.token, get_grant_signer(get_settings()), audience=body.audience)
    except GrantError as exc:
        raise AuthError(str(exc), status=401, code="invalid_grant") from exc
    require_tenant(principal, payload["tenant"])
    return payload
