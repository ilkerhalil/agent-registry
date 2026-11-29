"""Kapsam bazlı kısa ömürlü kimlik bilgisi (grant).

Resolve yanıtı, manifestin `data_scopes` kümesini ve son kullanma tarihini taşıyan
imzalı bir token içerir. Araç/veri katmanı bu token'ı doğrulayarak ajanın gerçekten
hangi kapsamlara sahip olduğunu registry'ye sormadan öğrenir.
"""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime

from .artifacts import canonical_bytes
from .signers import Signer, SignerError


class GrantError(Exception):
    """Grant token'ı bozuk, imzası geçersiz veya süresi dolmuş."""


def issue_grant(
    *,
    signer: Signer,
    agent: str,
    tenant: str,
    version: str,
    env: str,
    scopes: list[str],
    audience: list[str],
    expires_at: datetime,
) -> dict:
    payload = {
        "agent": agent,
        "tenant": tenant,
        "version": version,
        "env": env,
        "scopes": sorted(scopes),
        "audience": sorted(audience),
        "expires_at": expires_at.isoformat(),
    }
    body = canonical_bytes(payload).decode("utf-8")
    token = base64.b64encode(body.encode("utf-8")).decode("ascii") + "." + signer.sign(body)
    return {
        "token": token,
        "scopes": payload["scopes"],
        "expires_at": payload["expires_at"],
    }


def verify_grant(token: str, signer: Signer, audience: str | None = None) -> dict:
    try:
        encoded, signature = token.rsplit(".", 1)
        body = base64.b64decode(encoded, validate=True).decode("utf-8")
        payload = json.loads(body)
    except Exception as exc:  # noqa: BLE001 - bozuk token tek tipe indirgenir
        raise GrantError("grant token is malformed") from exc
    if not isinstance(payload, dict):
        raise GrantError("grant token is malformed")

    try:
        signer.verify(body, signature)
    except SignerError as exc:
        raise GrantError(f"grant signature rejected: {exc}") from exc

    try:
        expires_at = datetime.fromisoformat(payload["expires_at"])
    except (KeyError, TypeError, ValueError) as exc:
        raise GrantError("grant expiry is invalid") from exc
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if expires_at <= datetime.now(UTC):
        raise GrantError("grant has expired")

    if audience is not None:
        allowed = set(payload.get("audience") or [])
        if "*" not in allowed and audience not in allowed:
            raise GrantError(f"grant is not valid for audience {audience}")
    return payload


def require_scopes(grant: dict, *scopes: str) -> None:
    """Araç tarafı: grant istenen kapsamları taşımıyorsa fail-closed."""
    missing = sorted(set(scopes) - set(grant.get("scopes") or []))
    if missing:
        raise GrantError(f"grant is missing scopes: {missing}")
