"""Manifest imzalama (HMAC-SHA256).

İmza biçimi geriye uyumludur:
- eski: `hmac-sha256:<hex>`
- yeni: `hmac-sha256:<kid>:<hex>` — anahtar rotasyonunda doğrulayıcı doğru anahtarı seçer.
"""

import hashlib
import hmac

PREFIX = "hmac-sha256:"


class SignerError(Exception):
    """Tüm imza backend'lerinin ortak hata tipi."""


class SignatureError(SignerError):
    pass


def _digest(payload: str, key: str) -> str:
    return hmac.new(key.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()


def sign(payload: str, key: str, kid: str | None = None) -> str:
    if not key:
        raise SignatureError("signing key cannot be empty")
    body = f"{PREFIX}{kid}:" if kid else PREFIX
    return body + _digest(payload, key)


def parse(signature: str) -> tuple[str | None, str]:
    """İmzayı (kid, digest) olarak çözer. Eski biçimde kid None döner."""
    if not signature or not signature.startswith(PREFIX):
        raise SignatureError("signature format is invalid")
    rest = signature[len(PREFIX) :]
    if ":" in rest:
        kid, digest = rest.split(":", 1)
        if not kid or not digest:
            raise SignatureError("signature format is invalid")
        return kid, digest
    return None, rest


def verify(payload: str, signature: str, key: str) -> None:
    _, digest = parse(signature)
    expected = _digest(payload, key)
    if not hmac.compare_digest(expected, digest):
        raise SignatureError("signature does not match the payload")
