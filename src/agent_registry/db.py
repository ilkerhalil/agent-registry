"""Veritabanı bağlantısı, transaction ve şema kurulumu."""

import hashlib
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from pathlib import Path
from typing import Any, cast

from psycopg import Connection
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .config import get_settings

_pool: ConnectionPool | None = None
_active_conn: ContextVar[Connection | None] = ContextVar("active_conn", default=None)


def pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        _pool = ConnectionPool(
            conninfo=get_settings().database_url,
            min_size=1,
            max_size=8,
            kwargs={"row_factory": dict_row},
            open=True,
        )
    return _pool


@contextmanager
def transaction() -> Iterator[Connection]:
    """Birden çok store çağrısını tek transaction'da birleştirir.

    Blok normal biterse commit, istisnada rollback (psycopg_pool davranışı).
    İç içe çağrılar dıştaki transaction'a katılır.
    """
    active = _active_conn.get()
    if active is not None:
        yield active
        return
    with pool().connection() as conn:
        token = _active_conn.set(conn)
        try:
            yield conn
        finally:
            _active_conn.reset(token)


def connection():
    """Aktif transaction varsa onu, yoksa havuzdan yeni bağlantı verir."""
    active = _active_conn.get()
    if active is not None:
        return nullcontext(active)
    return pool().connection()


def ping() -> None:
    """Hazırlık kontrolü: havuzdan bağlantı alıp basit bir sorgu çalıştırır."""
    with pool().connection() as conn:
        conn.execute("SELECT 1")


def close_pool() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


def schema_dir() -> Path:
    """Şema dosyalarının dizini: kurulu tekerlekte paket içi, kaynak ağacında repo kökü.

    Tekerlek `agent_registry/sql/` taşır; `pip install docket-server` sonrası
    `docket init-db` oradan okur. Kaynak ağacında `parents[2]/sql` (repo kökü) öncelikli,
    böylece düzenlenen migration hemen uygulanır.
    """
    repo = Path(__file__).resolve().parents[2] / "sql"
    if repo.is_dir():
        return repo
    packaged = Path(__file__).resolve().parent / "sql"
    if packaged.is_dir():
        return packaged
    return repo


def init_schema() -> None:
    """sql/*.sql dosyalarını sırayla uygular; değişmeyen dosyaları atlar.

    `schema_migration` defteri her dosyanın sha256'sını tutar. Dosya değişirse
    yeniden uygulanır; aksi hâlde her açılışta constraint/index drop-recreate
    döngüsü oluşmaz.
    """
    sql_dir = schema_dir()
    files = sorted(sql_dir.glob("*.sql"))
    if not files:
        raise RuntimeError(f"şema dosyası bulunamadı: {sql_dir}")

    with pool().connection() as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS schema_migration (
                   filename   TEXT PRIMARY KEY,
                   checksum   TEXT NOT NULL,
                   applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
               )"""
        )
        rows = cast(
            list[dict[str, Any]],
            conn.execute("SELECT filename, checksum FROM schema_migration").fetchall(),
        )
        applied = {row["filename"]: row["checksum"] for row in rows}
        # Bir dosya değiştiyse sonraki dosyalar da yeniden uygulanır: aksi hâlde
        # önceki bir dosyanın yeniden koşması sonraki migration'ların etkisini ezer.
        force = False
        for path in files:
            sql = path.read_text(encoding="utf-8")
            checksum = hashlib.sha256(sql.encode("utf-8")).hexdigest()
            if applied.get(path.name) == checksum and not force:
                continue
            conn.execute(sql)
            conn.execute(
                """INSERT INTO schema_migration (filename, checksum)
                   VALUES (%s, %s)
                   ON CONFLICT (filename) DO UPDATE
                     SET checksum = EXCLUDED.checksum, applied_at = now()""",
                (path.name, checksum),
            )
            force = True
        conn.commit()
