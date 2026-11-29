"""Webhook sırlarının durağan hâlde şifrelenmesi."""

from __future__ import annotations

import pytest
from cryptography.fernet import Fernet

from agent_registry.config import get_settings
from agent_registry.crypto import SecretError, decrypt_secret, encrypt_secret
from agent_registry.db import pool
from agent_registry.service import RegistryError
from agent_registry.service.webhooks import upsert_webhook

SECRET = "webhook-secret-0123456789"


def test_roundtrip_hides_the_plaintext():
    token = encrypt_secret(SECRET)

    assert token.startswith("enc:v1:")
    assert SECRET not in token
    assert decrypt_secret(token) == SECRET


def test_wrong_key_cannot_decrypt(monkeypatch):
    token = encrypt_secret(SECRET)
    monkeypatch.setenv("REGISTRY_WEBHOOK_KEY", Fernet.generate_key().decode("ascii"))
    get_settings.cache_clear()

    with pytest.raises(SecretError, match="could not be decrypted"):
        decrypt_secret(token)
    get_settings.cache_clear()


def test_missing_key_rejects_webhook_writes(monkeypatch):
    monkeypatch.delenv("REGISTRY_WEBHOOK_KEY", raising=False)
    get_settings.cache_clear()

    with pytest.raises(RegistryError, match="not configured"):
        upsert_webhook(
            tenant="denizbank",
            name="ops",
            url="https://example.test/hook",
            secret=SECRET,
            events=["agent.register"],
            active=True,
            actor="security-bot",
        )
    get_settings.cache_clear()


def test_database_stores_only_ciphertext(security_client):
    r = security_client.put(
        "/v1/webhooks/ops",
        json={
            "url": "https://example.test/hook",
            "secret": SECRET,
            "events": ["agent.register"],
        },
    )
    assert r.status_code == 200

    with pool().connection() as conn:
        row = conn.execute("SELECT secret, secret_enc FROM webhook").fetchone()

    assert row["secret"] == ""
    assert row["secret_enc"].startswith("enc:v1:")
    assert SECRET not in row["secret_enc"]
