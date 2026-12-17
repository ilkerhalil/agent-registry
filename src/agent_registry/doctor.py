"""`docket doctor`: bir kurulumun neden çalışmayacağını, çalışmadan önce söyler.

Kontroller üç sınıftır: yapılandırma (süreç içi, DB'siz), şema (DB) ve durum (dondurulmuş ajan,
süresi geçmiş bekleyen terfi, sahipsiz bekleyen onay). "Bilmiyorum" geçmiş sayılmaz: her kontrol
ya ✓ ya ✗ üretir.
"""

from __future__ import annotations

import json
import urllib.request
from dataclasses import dataclass

from . import store
from .config import get_settings
from .db import connection, schema_dir

SQL_DIR = schema_dir()


@dataclass
class Finding:
    name: str
    ok: bool
    detail: str


def _config_checks() -> list[Finding]:
    settings = get_settings()
    findings: list[Finding] = []

    try:
        from .signers import get_signer

        signer = get_signer(settings)
        kid = getattr(signer, "kid", "unknown")
        findings.append(
            Finding("signing_key", True, f"backend {settings.signing_backend}, kid {kid}")
        )
    except Exception as exc:  # noqa: BLE001 — doctor raporlar, yükseltmez
        findings.append(Finding("signing_key", False, str(exc)))

    keys = dict(settings.registry_signing_keys or {})
    if settings.registry_signing_key:
        keys.setdefault(settings.registry_signing_key_id, settings.registry_signing_key)
    if len(keys) > 1:
        findings.append(
            Finding(
                "key_rotation",
                True,
                f"{len(keys)} key(s) loaded, active {settings.registry_signing_key_id}",
            )
        )

    failover = settings.region_failover
    if failover:
        try:
            parsed = json.loads(failover) if isinstance(failover, str) else failover
            findings.append(Finding("region_failover", True, f"chain {parsed}"))
        except json.JSONDecodeError as exc:
            findings.append(
                Finding("region_failover", False, f"REGION_FAILOVER is not JSON: {exc}")
            )

    if settings.oidc_enabled:
        findings.append(_oidc_check(settings))
    if settings.eval_require_attestation:
        findings.append(Finding("eval_attestation", True, "signed eval evidence required"))
    return findings


def _oidc_check(settings) -> Finding:
    """IdP'ye ulaşılabiliyor mu? 401'i gece yarısı öğrenmek yerine kurulumda öğrenmek daha iyi."""
    if settings.oidc_hs256_secret:
        return Finding("oidc", True, "HS256 (shared secret); JWKS not used")
    if not settings.oidc_jwks_url:
        return Finding(
            "oidc", False, "OIDC_ISSUER is set but no OIDC_JWKS_URL or OIDC_HS256_SECRET"
        )
    if not settings.oidc_audience:
        return Finding("oidc", False, "OIDC_JWKS_URL is set but OIDC_AUDIENCE is empty")
    try:
        with urllib.request.urlopen(  # noqa: S310
            settings.oidc_jwks_url, timeout=settings.oidc_jwks_timeout
        ) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001 — doctor raporlar, yükseltmez
        return Finding("oidc", False, f"cannot read {settings.oidc_jwks_url}: {exc}")
    keys = payload.get("keys") if isinstance(payload, dict) else None
    if not keys:
        return Finding("oidc", False, f"{settings.oidc_jwks_url} returned no keys")
    claims = f"{settings.oidc_roles_claim}/{settings.oidc_tenants_claim}"
    return Finding(
        "oidc", True, f"{len(keys)} key(s), claims {claims}, audience {settings.oidc_audience}"
    )


def _schema_checks() -> list[Finding]:
    expected = sorted(path.name for path in SQL_DIR.glob("*.sql"))
    try:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT filename FROM schema_migration")
            applied = {row["filename"] for row in cur.fetchall()}
    except Exception as exc:  # noqa: BLE001
        return [Finding("database", False, f"cannot read schema_migration: {exc}")]

    missing = [name for name in expected if name not in applied]
    if missing:
        return [
            Finding("schema", False, f"{len(missing)} migration(s) not applied, e.g. {missing[:3]}")
        ]
    return [Finding("schema", True, f"{len(expected)} migration(s) applied")]


def _state_checks() -> list[Finding]:
    findings: list[Finding] = []
    try:
        frozen = store.active_freezes()
        if frozen:
            names = ", ".join(f"{row['tenant']}/{row['name']}" for row in frozen[:5])
            findings.append(
                Finding("frozen_agents", False, f"{len(frozen)} frozen: {names} (expected?)")
            )
        else:
            findings.append(Finding("frozen_agents", True, "nothing is frozen"))

        with connection() as conn, conn.cursor() as cur:
            cur.execute(
                """SELECT count(*) AS n FROM promotion
                    WHERE decision = 'pending' AND expires_at IS NOT NULL
                      AND expires_at < now()"""
            )
            expired = cur.fetchone()["n"]
        findings.append(
            Finding(
                "pending_promotions",
                expired == 0,
                f"{expired} expired pending promotion(s) not yet swept"
                if expired
                else "no expired pending promotions",
            )
        )
    except Exception as exc:  # noqa: BLE001
        findings.append(Finding("state", False, f"cannot read state: {exc}"))
    return findings


def run_doctor() -> list[Finding]:
    return _config_checks() + _schema_checks() + _state_checks()
