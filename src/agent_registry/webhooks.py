"""Webhook outbox teslimatı: audit olaylarını imzalı POST ile dışarı taşır."""

from __future__ import annotations

import urllib.error
import urllib.request
from collections.abc import Callable

from . import signing, store
from .artifacts import canonical_bytes
from .config import get_settings
from .crypto import SecretError, decrypt_secret

Transport = Callable[[str, bytes, str, float], None]


def _default_transport(url: str, body: bytes, signature: str, timeout: float) -> None:
    request = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "X-Registry-Signature": signature,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if response.status >= 300:
                raise RuntimeError(f"webhook responded {response.status}")
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"webhook responded {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"webhook unreachable: {exc}") from exc


def deliver_once(
    *, limit: int = 50, timeout: float = 5.0, transport: Transport | None = None
) -> dict:
    """Vadesi gelen teslimatları bir tur dener; başarısızları geri çekilmeye bırakır."""
    settings = get_settings()
    send = transport or _default_transport
    delivered = 0
    failed = 0
    for row in store.due_webhook_deliveries(limit):
        payload = {
            "id": row["event_id"],
            "action": row["action"],
            "object_type": row["object_type"],
            "object_id": row["object_id"],
            "actor": row["actor"],
            "ts": row["ts"].isoformat(),
            "detail": row["detail"],
        }
        body = canonical_bytes(payload)
        try:
            secret = decrypt_secret(row["secret"])
            signature = signing.sign(body.decode("utf-8"), secret)
        except SecretError as exc:
            store.mark_delivery_failed(
                row["delivery_id"],
                str(exc)[:200],
                settings.webhook_retry_seconds,
                settings.webhook_max_attempts,
            )
            failed += 1
            continue
        try:
            send(row["url"], body, signature, timeout)
        except Exception as exc:  # noqa: BLE001 - teslim hatası tek tipe indirgenir
            store.mark_delivery_failed(
                row["delivery_id"],
                str(exc)[:200],
                settings.webhook_retry_seconds,
                settings.webhook_max_attempts,
            )
            failed += 1
        else:
            store.mark_delivery_delivered(row["delivery_id"])
            delivered += 1
    return {"delivered": delivered, "failed": failed}
