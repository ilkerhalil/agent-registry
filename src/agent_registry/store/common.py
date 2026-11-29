"""Ortak satır yardımcıları."""

from typing import Any


def _one(cur) -> dict[str, Any] | None:
    return cur.fetchone()
