"""Süreç içi ölçüm: gate ve Merkle kökü.

    uv run python ops/bench/inproc.py gate
    uv run python ops/bench/inproc.py merkle --runs 5

`gate` örnek manifestleri N kez değerlendirir (CLI'nin aksine yorumlayıcı açılışı
ölçüye karışmaz). `merkle` sunum yolunu ölçer: kalıcı düğümlerden kök, dahil etme kanıtı, tutarlılık
kanıtı — yanında eski "tüm defteri oku ve hash'le" yolunun tek seferlik maliyeti
karşılaştırma için durur. Eksik yapraklar ilk çağrıda ağaca eklenir; ölçüm öncesi
`service.root()` bir kez çağrılır.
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
    """Şeffaflık uçlarının sunum yolu: düğümler kalıcı, istek başına O(log n).

    Eski yol (tüm audit_event'i oku, her satırı hash'le, ağacı kur) yalnız karşılaştırma
    için yanında ölçülür; servis edilen yol değildir.
    """
    from agent_registry import store
    from agent_registry.db import close_pool
    from agent_registry.service import transparency as service
    from agent_registry.transparency import leaf_hash, merkle_root

    try:
        rows = store.audit_tree_rows()
        if not rows:
            print("defter boş: önce bir şeyler çalıştırın (examples/demo.py) veya satır ekleyin")
            return 2
        size = len(rows)
        built = service.root()
        if built["tree_size"] != size:
            print(f"ağaç boyutu uyuşmuyor: {built['tree_size']} != {size}")
            return 2

        root_ms, root_p95 = _timed(service.root, runs)
        proof_ms, _ = _timed(lambda: service.proof(int(rows[size // 2]["id"])), runs)
        cons_ms, _ = _timed(lambda: service.consistency(max(1, size // 2)), runs)
        full_ms, _ = _timed(
            lambda: merkle_root([leaf_hash(row) for row in store.audit_tree_rows()]), 1
        )

        print(f"yaprak: {size}")
        print(f"  kök (düğümlerden)   : {root_ms:8.2f} ms  (p95 {root_p95:.2f} ms)")
        print(f"  dahil etme kanıtı   : {proof_ms:8.2f} ms")
        print(f"  tutarlılık kanıtı   : {cons_ms:8.2f} ms")
        print(f"  eski yol (tüm okuma): {full_ms:8.1f} ms  (istek başına değil; karşılaştırma)")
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
