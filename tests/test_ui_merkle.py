"""Tarayıcıdaki Merkle doğrulaması, Python'un ürettiği kanıtlarla aynı kökü buluyor mu?

Şeffaflık ekranı kanıtı istemcide katlıyor (`web/merkle.js`). İki taraf ayrışırsa ekran
"NOT in the tree" der ve kimse nedenini anlamaz; bu yüzden formül burada, gerçek kanıtlarla
sınanır: Python kanıtı üretir, node aynı kanıtı katlar, kökler karşılaştırılır.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest

from agent_registry.transparency import inclusion_proof, leaf_hash, merkle_root

MERKLE_JS = Path("src/agent_registry/web/merkle.js")


def _leaf(index: int) -> str:
    """`audit_tree_rows()` satırının şekli: ts bir datetime, detail serbest JSONB."""
    return leaf_hash(
        {
            "id": index,
            "actor": "t",
            "action": "a",
            "object_type": "x",
            "object_id": str(index),
            "before_hash": None,
            "after_hash": None,
            "ts": datetime(2026, 1, 1, tzinfo=UTC),
            "detail": {"n": index},
        }
    )


HARNESS = """
import { readFileSync } from "node:fs";
const source = readFileSync(process.argv[2], "utf8");
const load = new Function(`${source}; return { foldToRoot };`);
const { foldToRoot } = load();
const input = JSON.parse(readFileSync(0, "utf8"));
const roots = [];
for (const item of input.cases) {
  roots.push(await foldToRoot(item.leaf, item.proof));
}
process.stdout.write(JSON.stringify(roots));
"""


def _fold_in_node(cases: list[dict]) -> list[str]:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed; the browser-side Merkle check is untested here")
    harness = Path("tests/_merkle_harness.mjs")
    harness.write_text(HARNESS, encoding="utf-8")
    try:
        result = subprocess.run(
            [node, str(harness), str(MERKLE_JS)],
            input=json.dumps({"cases": cases}),
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    finally:
        harness.unlink(missing_ok=True)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@pytest.mark.parametrize("size", [1, 2, 3, 4, 5, 7, 8, 13, 16, 21])
def test_the_browser_folds_every_proof_to_the_same_root(size):
    leaves = [_leaf(i) for i in range(size)]
    root = merkle_root(leaves)
    cases = [
        {"leaf": leaves[index], "proof": inclusion_proof(leaves, index)} for index in range(size)
    ]

    roots = _fold_in_node(cases)

    assert roots == [root] * size


def test_a_tampered_proof_folds_to_a_different_root():
    leaves = [_leaf(i) for i in range(8)]
    root = merkle_root(leaves)
    proof = inclusion_proof(leaves, 3)
    broken = [{"side": step["side"], "hash": "sha256:" + "0" * 64} for step in proof]

    roots = _fold_in_node([{"leaf": leaves[3], "proof": broken}])

    assert roots[0] != root


def test_the_page_loads_the_helper_before_the_app():
    html = Path("src/agent_registry/web/index.html").read_text(encoding="utf-8")

    assert html.index("/ui/merkle.js") < html.index("/ui/app.js")
