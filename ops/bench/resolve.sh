#!/usr/bin/env bash
# resolve p95 ölçümü: her VU seviyesi için taze veritabanı, aynı defter boyu (5k satır).
# Kullanım: ops/bench/resolve.sh   (k6 imajı ve 5433'teki Postgres gerekir)
set -euo pipefail

BASE=${BASE:-agentregistry}
PG="psql -h 127.0.0.1 -p 5433 -U registry -d $BASE -tAc"
PGPASSWORD=${PGPASSWORD:-registry}
export PGPASSWORD

for vus in 1 10 20 40; do
  db="perf_v$vus"
  port=$((8160 + vus))
  $PG "drop database if exists $db" >/dev/null
  $PG "create database $db" >/dev/null

  DATABASE_URL="postgresql://registry:$PGPASSWORD@127.0.0.1:5433/$db" \
  REGISTRY_SIGNING_KEY=perf-key \
    uv run docket init-db >/dev/null

  DATABASE_URL="postgresql://registry:$PGPASSWORD@127.0.0.1:5433/$db" \
  REGISTRY_SIGNING_KEY=perf-key \
    uv run python examples/demo.py >/dev/null

  # Her seviye aynı defter boyundan başlasın: kök hesabı resolve'u etkilemez ama
  # denetim tablosunun insert maliyeti boyla artıyor, karşılaştırma ancak böyle adil.
  psql -h 127.0.0.1 -p 5433 -U registry -d "$db" -q >/dev/null <<'SQL'
insert into audit_event (actor, action, object_type, object_id, detail)
select 'bench', 'bench.fill', 'agent', 'filler-' || g, ('{"n":' || g || '}')::jsonb
from generate_series(1, 5000) g;
SQL

  DATABASE_URL="postgresql://registry:$PGPASSWORD@127.0.0.1:5433/$db" \
  REGISTRY_SIGNING_KEY=perf-key \
  REGISTRY_API_KEYS='{"rt-1":{"actor":"bench","roles":["runtime"],"tenants":["denizbank"]}}' \
    uv run docket serve --port "$port" >/tmp/bench-serve-$vus.log 2>&1 &
  server=$!
  trap 'kill $server 2>/dev/null || true' EXIT
  for _ in $(seq 1 40); do
    curl -sf "http://127.0.0.1:$port/healthz" >/dev/null && break
    sleep 0.5
  done

  docker run --rm --network host -v "$PWD/ops/k6:/scripts" \
    -e REGISTRY_URL="http://127.0.0.1:$port" -e REGISTRY_API_KEY=rt-1 \
    -e REGISTRY_TENANT=denizbank -e REGISTRY_AGENT=claim-triage \
    grafana/k6:0.54.0 run --vus "$vus" --duration 30s \
    --summary-trend-stats "avg,med,p(95),p(99),max" \
    /scripts/resolve.js >/tmp/bench-k6-$vus.log 2>&1 || true

  kill $server 2>/dev/null || true
  wait $server 2>/dev/null || true
  trap - EXIT

  python3 - "$vus" "/tmp/bench-k6-$vus.log" <<'PY'
import re, sys
vus, path = sys.argv[1], sys.argv[2]
text = open(path, errors="replace").read().replace("\r", "")
dur = re.search(r"http_req_duration\.+: (?:avg=[^\n]*)", text)
reqs = re.search(r"http_reqs\.+: (\d+)\s+([\d.]+)/s", text)
vals = dict(re.findall(r"(avg|med|p\(95\)|p\(99\)|max)=([\d.]+)(?:ms|s|µs)", dur.group(0))) if dur else {}
# k6 birimleri karışık yazabilir (s/ms/µs); ms'e çevir.
def to_ms(key):
    m = re.search(rf"{re.escape(key)}=([\d.]+)(µs|ms|s)", dur.group(0)) if dur else None
    if not m:
        return float("nan")
    value, unit = float(m.group(1)), m.group(2)
    return value / 1000 if unit == "µs" else value * 1000 if unit == "s" else value
rate = float(reqs.group(2)) if reqs else float("nan")
print(f"vus={vus:>3}  {rate:7.1f} req/s  med={to_ms('med'):6.1f}ms  p95={to_ms('p(95)'):6.1f}ms  p99={to_ms('p(99)'):6.1f}ms")
PY
done
