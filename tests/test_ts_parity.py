"""TypeScript SDK'nın fixture'ı Python tarafıyla aynı baytları taşıyor mu?

Kontrat iki taraflı kilitli: bu test fixture'ı yeniden üretip karşılaştırır, node
testi ise aynı fixture'ı `verifyEnvelopeText` ile doğrular. Python'da kanonik JSON
değişirse burası, JS'te sayı biçimi değişirse `npm test` düşer.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path


def _fixture_module():
    path = Path("scripts/emit_resolve_fixture.py")
    spec = importlib.util.spec_from_file_location("emit_resolve_fixture", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_fixture_matches_what_python_produces_now():
    module = _fixture_module()
    expected = json.dumps(module.build(), indent=2, ensure_ascii=False, sort_keys=False) + "\n"
    committed = module.FIXTURE.read_text(encoding="utf-8")

    assert committed == expected, (
        "sdk/typescript/test/fixtures/resolve-python.json is stale; "
        "regenerate with `uv run python scripts/emit_resolve_fixture.py`"
    )


def test_fixture_keeps_an_integer_looking_float():
    """Kanonik JSON'da `1.0` float olarak durmalı: JS bunu int'e çöktüğü için tek işaret bu."""
    module = _fixture_module()
    text = module.FIXTURE.read_text(encoding="utf-8")
    payload = json.loads(text)

    assert '"budget_usd_per_task": 1.0' in text
    assert isinstance(payload["manifest"]["model_policy"]["budget_usd_per_task"], float)
    assert '"max_latency_p95_ms": 2500' in text
    assert isinstance(payload["manifest"]["model_policy"]["max_latency_p95_ms"], int)


def test_fixture_hash_is_the_python_hash():
    from docket.manifest import AgentManifest

    module = _fixture_module()
    payload = json.loads(module.FIXTURE.read_text(encoding="utf-8"))
    manifest = AgentManifest.model_validate(payload["manifest"])

    assert manifest.sha256() == payload["manifest_hash"]
