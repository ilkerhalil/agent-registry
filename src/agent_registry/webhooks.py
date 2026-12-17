"""Webhook outbox teslimatı: audit olaylarını imzalı POST ile dışarı taşır."""

from __future__ import annotations

import ipaddress
import socket
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable

from . import signing, store
from .artifacts import canonical_bytes
from .config import get_settings
from .crypto import SecretError, decrypt_secret

Transport = Callable[[str, bytes, str, float], None]


def check_webhook_target(url: str, *, allow_link_local: bool = False) -> None:
    """Webhook hedefini doğrular: http(s) ve (izin yoksa) link-local değil.

    Link-local (`169.254.0.0/16`, `fe80::/10`) bulut metadata uçlarının adresidir; bir webhook
    kaydı sunucuyu oraya konuşturmamalı. Özel ağ adresleri bilinçli olarak serbest: kendi
    barındırdığı kurulumlarda alıcı iç ağdadır. Çözümlenemeyen ad kayıt anında reddedilmez
    (teslimde zaten başarısız olur); literal IP ve çözümlenen adresler denetlenir.
    """
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("webhook url must be http(s) with a host")
    if allow_link_local:
        return
    host = parsed.hostname
    try:
        addresses = {
            info[4][0]
            for info in socket.getaddrinfo(host, parsed.port or 80, proto=socket.IPPROTO_TCP)
        }
    except OSError:
        try:
            addresses = {str(ipaddress.ip_address(host))}
        except ValueError:
            return
    for address in addresses:
        text = address.rsplit("%", 1)[0] if isinstance(address, str) else str(address)
        ip = ipaddress.ip_address(text)
        if ip.is_link_local or ip.is_unspecified or ip.is_multicast:
            raise ValueError(f"webhook target {host} resolves to a refused address ({address})")


class _RefuseRedirects(urllib.request.HTTPRedirectHandler):
    """Yönlendirmeyi reddeder: 302 ile kayıtlı hedefi aşıp içeri giden yol kapanır."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        raise RuntimeError(f"webhook redirect refused ({code} -> {newurl})")


def _default_transport(url: str, body: bytes, signature: str, timeout: float) -> None:
    settings = get_settings()
    try:
        check_webhook_target(url, allow_link_local=settings.webhook_allow_link_local)
    except ValueError as exc:
        raise RuntimeError(f"webhook target refused: {exc}") from exc
    request = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "X-Registry-Signature": signature,
        },
        method="POST",
    )
    opener = urllib.request.build_opener(_RefuseRedirects())
    try:
        with opener.open(request, timeout=timeout) as response:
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
