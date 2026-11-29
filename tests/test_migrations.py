"""Migration defteri: dosyalar bir kez uygulanır, değişince yeniden."""

from __future__ import annotations

import hashlib
from pathlib import Path

from agent_registry.db import init_schema, pool

SQL_DIR = Path(__file__).resolve().parents[1] / "sql"


def _recorded() -> dict[str, str]:
    with pool().connection() as conn:
        rows = conn.execute("SELECT filename, checksum FROM schema_migration").fetchall()
    return {row["filename"]: row["checksum"] for row in rows}


def test_every_sql_file_is_recorded():
    init_schema()

    recorded = _recorded()

    assert set(recorded) == {path.name for path in SQL_DIR.glob("*.sql")}


def test_unchanged_files_are_skipped_and_changed_files_reapply():
    init_schema()
    first = _recorded()

    init_schema()
    assert _recorded() == first

    with pool().connection() as conn:
        conn.execute(
            "UPDATE schema_migration SET checksum = 'stale' WHERE filename = %s",
            ("001_schema.sql",),
        )
        conn.commit()

    init_schema()

    expected = hashlib.sha256(
        (SQL_DIR / "001_schema.sql").read_text(encoding="utf-8").encode("utf-8")
    ).hexdigest()
    assert _recorded()["001_schema.sql"] == expected
