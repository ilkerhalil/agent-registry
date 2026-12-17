"""Webhook yönetimi (outbox teslimatı `webhooks.py`'de)."""

from .. import store
from ..config import get_settings
from ..crypto import SecretError, encrypt_secret
from ..db import transaction
from ..webhooks import check_webhook_target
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
    try:
        check_webhook_target(url, allow_link_local=get_settings().webhook_allow_link_local)
    except ValueError as exc:
        raise RegistryError(str(exc), status=422, code="invalid_webhook") from exc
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
