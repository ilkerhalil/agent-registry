"""Süreç içi ölçüm: gate ve Merkle kökü.

    uv run python ops/bench/inproc.py gate
    uv run python ops/bench/inproc.py merkle --runs 5

`gate` örnek manifestleri N kez değerlendirir (CLI'nin aksine yorumlayıcı açılışı
ölçüye karışmaz). `merkle` mevcut `DATABASE_URL` defterini üç parçaya ayırır:
satır çekme, yaprak hash'i, ağaç kurulumu — hangisinin baskın olduğu, kökü
hızlandırmanın nereden geçtiğini söyler.
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path

import yaml


def _timed(fn, runs: int) -> tuple[float, float]:
    samples = []
    for _ in range(runs):
        started = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - started) * 1000)
    samples.sort()
    return statistics.median(samples), samples[int(len(samples) * 0.95)]


def bench_gate(iterations: int) -> int:
    from agent_registry.gate import load_catalogs, run_gate

    catalogs = load_catalogs("catalogs")
    rows = []
    for manifest_path in sorted(Path("examples").glob("*.manifest.yaml")):
        evidence_path = manifest_path.with_name(
            manifest_path.name.replace(".manifest.yaml", ".eval.json")
        )
        if not evidence_path.exists():
            continue
        manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
        evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
        latencies = []
        checks = []
        for _ in range(iterations):
            started = time.perf_counter()
            checks = run_gate(manifest, catalogs=catalogs, eval_result=evidence)
            latencies.append((time.perf_counter() - started) * 1000)
        latencies.sort()
        passed = all(check.passed for check in checks)
        rows.append(
            (
                manifest_path.name,
                passed,
                len(checks),
                statistics.median(latencies),
                latencies[int(len(latencies) * 0.95)],
            )
        )

    print(f"{'manifest':34} {'result':7} {'checks':>6} {'median ms':>10} {'p95 ms':>8}")
    for name, passed, count, median, p95 in rows:
        print(f"{name:34} {'PASS' if passed else 'FAIL':7} {count:6d} {median:10.3f} {p95:8.3f}")
    return 0


def bench_merkle(runs: int) -> int:
    from agent_registry import store
    from agent_registry.db import close_pool
    from agent_registry.transparency import leaf_hash, merkle_root

    try:
        rows = store.audit_tree_rows()
        if not rows:
            print("defter boş: önce bir şeyler çalıştırın (examples/demo.py) veya satır ekleyin")
            return 2
        leaves = [leaf_hash(row) for row in rows]

        fetch_ms, _ = _timed(store.audit_tree_rows, runs)
        hash_ms, _ = _timed(lambda: [leaf_hash(row) for row in rows], runs)
        tree_ms, _ = _timed(lambda: merkle_root(leaves), runs)

        size = len(rows)
        print(f"yaprak: {size}")
        print(f"  satır çekme  : {fetch_ms:8.1f} ms  ({fetch_ms / size * 1000:5.2f} µs/yaprak)")
        print(f"  yaprak hash  : {hash_ms:8.1f} ms  ({hash_ms / size * 1000:5.2f} µs/yaprak)")
        print(f"  ağaç kurulum : {tree_ms:8.1f} ms  ({tree_ms / size * 1000:5.2f} µs/yaprak)")
        print(f"  toplam       : {fetch_ms + hash_ms + tree_ms:8.1f} ms")
        return 0
    finally:
        close_pool()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    gate = sub.add_parser("gate", help="örnek manifestler üzerinde gate süresi")
    gate.add_argument("--iterations", type=int, default=200)
    merkle = sub.add_parser("merkle", help="şeffaflık kökünün üç bileşeni")
    merkle.add_argument("--runs", type=int, default=5)
    args = parser.parse_args()
    if args.command == "gate":
        return bench_gate(args.iterations)
    return bench_merkle(args.runs)


if __name__ == "__main__":
    raise SystemExit(main())
