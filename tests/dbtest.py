"""Testlerin hangi veritabanına bağlanacağını belirleyen tek yer.

Test paketi her testten önce tüm tabloları TRUNCATE eder. Bu yüzden paket,
adı `_test` ile bitmeyen bir veritabanına karşı **koşmayı reddeder**: demo ve
e2e verisi ayrı bir veritabanında kalır, yanlışlıkla paylaşılan bir ortama
bağlanmak da imkânsızlaşır.
"""

from __future__ import annotations

import os
import re
from urllib.parse import urlsplit, urlunsplit

import psycopg

DEFAULT_URL = "postgresql://registry:registry@127.0.0.1:5433/agentregistry"


def assert_test_database(url: str) -> str:
    """URL'in veritabanı adını doğrular ve döndürür; değilse `RuntimeError`."""
    name = urlsplit(url).path.lstrip("/")
    if not name.endswith("_test"):
        raise RuntimeError(
            f"testler '{name}' veritabanına karşı koşmayı reddediyor: paket tüm tabloları "
            "TRUNCATE eder. `REGISTRY_TEST_DATABASE_URL` ile adı '_test' ile biten bir "
            "veritabanı verin."
        )
    if not re.fullmatch(r"[a-z_][a-z0-9_]*", name):
        raise RuntimeError(f"güvenli olmayan test veritabanı adı: {name!r}")
    return name


def ensure_database(url: str) -> None:
    """Test veritabanı yoksa oluşturur (idempotent, yarışa dayanıklı)."""
    name = assert_test_database(url)
    admin = urlunsplit(urlsplit(url)._replace(path="/postgres"))
    with psycopg.connect(admin, autocommit=True, connect_timeout=5) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone()
        if not exists:
            conn.execute(f'CREATE DATABASE "{name}"')


def test_database_url(base: str | None = None, *, create: bool = True) -> str:
    """`REGISTRY_TEST_DATABASE_URL` ya da taban URL'den türetilmiş test URL'i.

    Türetme kuralı: veritabanı adına `_test` eklenir (`agentregistry` ->
    `agentregistry_test`). Zaten `_test` ile bitiyorsa dokunulmaz.
    """
    explicit = os.environ.get("REGISTRY_TEST_DATABASE_URL")
    if explicit:
        assert_test_database(explicit)
        if create:
            ensure_database(explicit)
        return explicit

    parts = urlsplit(base or os.environ.get("DATABASE_URL") or DEFAULT_URL)
    name = parts.path.lstrip("/") or "agentregistry"
    target = name if name.endswith("_test") else f"{name}_test"
    url = urlunsplit(parts._replace(path="/" + target))
    assert_test_database(url)
    if create:
        ensure_database(url)
    return url
