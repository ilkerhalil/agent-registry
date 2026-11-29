"""Webhook sırlarının durağan hâlde şifrelenmesi (Fernet).

`REGISTRY_WEBHOOK_KEY` geçerli bir Fernet anahtarı olmalıdır. Eski düz metin
kayıtları okuma tarafında desteklenir; yeni kayıtlar yalnız şifreli saklanır.
"""

from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken

from .config import get_settings

PREFIX = "enc:v1:"


class SecretError(Exception):
    """Anahtar yapılandırılmamış, geçersiz ya da şifre çözülemedi."""


def _fernet() -> Fernet:
    key = get_settings().registry_webhook_key
    if not key:
        raise SecretError("REGISTRY_WEBHOOK_KEY is not configured")
    try:
        return Fernet(key.encode("utf-8"))
    except (TypeError, ValueError) as exc:
        raise SecretError("REGISTRY_WEBHOOK_KEY is not a valid Fernet key") from exc


def encrypt_secret(value: str) -> str:
    token = _fernet().encrypt(value.encode("utf-8")).decode("ascii")
    return PREFIX + token


def decrypt_secret(value: str) -> str:
    if not value.startswith(PREFIX):
        return value  # eski düz metin kaydı
    try:
        token = value.removeprefix(PREFIX).encode("ascii")
        return _fernet().decrypt(token).decode("utf-8")
    except (InvalidToken, ValueError) as exc:
        raise SecretError("webhook secret could not be decrypted") from exc
