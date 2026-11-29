"""OpenAPI sözleşmesi: public API şekli sessizce değişmesin."""

from __future__ import annotations

import json
from pathlib import Path

from agent_registry.api import app

ROOT = Path(__file__).resolve().parents[1]


def test_openapi_matches_the_committed_snapshot():
    snapshot = json.loads((ROOT / "docs" / "openapi.json").read_text(encoding="utf-8"))

    assert app.openapi() == snapshot
