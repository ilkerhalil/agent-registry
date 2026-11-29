"""Webhook yönetimi (outbox teslimatı `webhooks.py`'de)."""

from .. import store
from ..crypto import SecretError, encrypt_secret
from ..db import transaction
from .common import RegistryError


def upsert_webhook(
    *,
    tenant: str,
    name: str,
    url: str,
    secret: str,
    events: list[str],
    active: bool,
    actor: str,
    source_ip: str | None = None,
) -> dict:
    if not url.startswith(("http://", "https://")):
        raise RegistryError("webhook url must be http(s)", status=422, code="invalid_webhook")
    if len(secret) < 16:
        raise RegistryError(
            "webhook secret must be at least 16 characters",
            status=422,
            code="invalid_webhook",
        )
    try:
        secret_enc = encrypt_secret(secret)
    except SecretError as exc:
        raise RegistryError(str(exc), status=503, code="webhook_key_unconfigured") from exc
    with transaction():
        row = store.upsert_webhook(
            tenant=tenant,
            name=name,
            url=url,
            secret_enc=secret_enc,
            events=events,
            active=active,
        )
        store.insert_audit(
            actor=actor,
            action="webhook.upsert",
            object_type="webhook",
            object_id=f"{tenant}/{name}",
            detail={"url": url, "events": events, "active": active},
            source_ip=source_ip,
        )
    return row


def list_webhooks(tenant: str | None = None) -> list[dict]:
    return store.list_webhooks(tenant)
