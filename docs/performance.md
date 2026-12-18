# Performance, measured

Three paths decide whether this registry is usable: `resolve` (every agent call starts with one),
the promotion gate (every release passes through it), and the transparency root (the proof that the
audit trail was not rewritten). The numbers below come from the scripts in `ops/bench/`, run on the
machine described at the bottom — not from a vendor benchmark, and not from another machine.

Reproduce all three:

```bash
bash ops/bench/resolve.sh                      # resolve under load, one fresh database per level
uv run python ops/bench/inproc.py gate         # the thirteen checks, 200 iterations each
DATABASE_URL=… uv run python ops/bench/inproc.py merkle --runs 5
```

## resolve

`ops/bench/resolve.sh` gives every load level the same starting point: a fresh database, one promoted
agent from `examples/demo.py`, and 5,000 audit rows, because `resolve` appends an audit row per call
and the table's insert cost grows with it. Each level runs 30 s at a fixed VU count against
`GET /v1/agents/denizbank/claim-triage/resolve?env=prod` (HMAC signature + grant, k6 sleeps 100 ms
between requests).

| VUs | req/s | median | p95 | p99 |
|---|---|---|---|---|
| 1 | 7.8 | 27.8 ms | 30.1 ms | 31.4 ms |
| 10 | 74.3 | 27.3 ms | 78.5 ms | 96.4 ms |
| 20 | 91.0 | 134.0 ms | 192.8 ms | 209.9 ms |
| 40 | 116.5 | 241.7 ms | 413.0 ms | 432.2 ms |

Read it as: **p95 stays under 100 ms up to ~75 requests/second** on one uvicorn worker; past that the
queue is visible (median jumps from 27 ms to 134 ms between 10 and 20 VUs) and the ceiling is ~120
requests/second at p95 above 400 ms.

The table is measured here, on a workstation. CI measures something narrower and less flattering:
`ops/k6/resolve.js` runs 10 VUs for 30 s on a shared GitHub runner and asserts `p(95)<400` — the
ceiling above, not the workstation's 78 ms at that load. The runner's tail is not this machine's tail:
two consecutive CI runs at the same 10 VUs measured median 7.2 ms / p95 21.7 ms at 89.7 req/s, then
median 17.3 ms / p95 253.9 ms at 67.8 req/s, both with zero failed requests — a tenfold spread in p95,
which is what a shared host does to a tail, not what a commit does. A threshold tight enough to flag the
second run would flag the runner; 400 ms is the one number a real regression has to cross before CI says
anything.

The absolute floor is ~27 ms per request in this configuration — and the signature is not what costs:
see *What a resolve actually does* below.

## What a resolve actually does

The same call, three depths, same database and same keys:

| measured where | median | p95 |
|---|---|---|
| `service.resolve(...)` in-process, no HTTP | 6.98 ms | 8.94 ms |
| through the ASGI stack (`TestClient`) | 16.80 ms | 21.92 ms |
| `/healthz` through `TestClient` — the harness's own floor | 5.35 ms | — |
| over HTTP at 1 VU (k6, table above) | 27.8 ms | 30.1 ms |
| `/healthz` over the same HTTP path | 0.75 ms | 0.80 ms |
| `signer.sign(200 B)` | 0.0059 ms | — |

Two things follow. **The HMAC signature is 0.1% of a resolve** (5.9 µs against ~7 ms); anyone
optimising this path should not start there. And **the 7 ms the service spends is database work** — the
lookup chain (agent → version → deployment → grant insert → audit insert), not CPU. Subtracting the
`TestClient` floor, the rest of the framework adds ~4.5 ms (auth, API-key parsing, validation,
serialisation), and the wire adds ~11 ms more at 1 VU — `/healthz` at 0.75 ms over HTTP shows that gap
is the request body's work in uvicorn and k6's accounting, not the network.

The lever, if this path ever needs to be faster, is fewer statements per resolve (one query for the
lookup chain, a batched grant+audit write), not a cheaper signature algorithm — Ed25519 would make an
invisible difference here.


## The promotion gate

Twelve checks over a manifest and its eval evidence, in-process, 200 iterations per example manifest:

| manifest | result | checks | median | p95 |
|---|---|---|---|---|
| `claim-triage.manifest.yaml` | PASS | 12 | 0.069 ms | 0.082 ms |
| `kb-rag.manifest.yaml` | PASS | 12 | 0.069 ms | 0.079 ms |
| `support-triage.manifest.yaml` | PASS | 12 | 0.070 ms | 0.080 ms |

The gate is free. What costs half a second is the CLI process:

```
$ time uv run docket gate --manifest examples/claim-triage.manifest.yaml --eval-result …eval.json
RESULT: PASS
0.59s
```

`0.58–0.59 s` across three runs, essentially all of it interpreter and `uv` start-up. In CI this is
irrelevant (one start per pipeline); in a loop, call `run_gate` directly instead of shelling out.

## The transparency root

The root is recomputed on every request — a cached root would lie the moment a row is appended — but
it is no longer recomputed *from the whole ledger*. Complete Merkle subtrees live in
`transparency_node`; a request appends any audit rows the tree has not seen (usually none) and folds
O(log n) stored nodes. Measured in-process on 20,000 audit rows
(`uv run python ops/bench/inproc.py merkle --runs 25`):

| call | median | p95 |
|---|---|---|
| `service.root()` | 5.5 ms | 10.1 ms |
| `service.proof(audit_id)` | 8.0 ms | — |
| `service.consistency(from_size)` | 7.2 ms | — |
| old path: read every row, hash, build the tree | 539.5 ms | — |

The first request after an upgrade or a bulk import builds the missing nodes once: **2.5 s for
20,000 rows** (~0.13 ms per leaf, two batch inserts). After that no audit row is read or hashed on
the serving path; the cost is a handful of indexed reads and one HMAC. Before this, the profile at
20,000 leaves was 74% leaf hashing (17.5 µs per leaf: canonical JSON plus SHA-256), 19% Postgres
fetch and 8% tree construction — which is why the lever was storing the tree, not making its
construction more incremental.

What the stored tree still checks: the last leaf is re-derived from `audit_event` on every request
and compared with the stored node — a head row that was changed or deleted answers `503
transparency_log_diverged`. `transparency_node` itself is append-only (UPDATE/DELETE refused by
trigger, TRUNCATE only in maintenance mode). What the root does *not* catch on its own is a rewrite
of a row in the middle of the ledger: that is caught by a verifier who checks an inclusion proof
against the row's own canonical leaf hash. The same trade every Merkle log makes: the tree is the
log's state, and the proofs let a third party audit it.

## What these numbers do not say

- **One process, one worker, no TLS, localhost.** `docket serve` runs one uvicorn worker by default;
  the database is `postgres:16-alpine` in Docker on the same host, reached over loopback. Nothing here
  is a capacity plan for a real deployment — it is the floor an operator can compare their own run to.
- **No caching layer, no connection-pool tuning.** Defaults from `.env.example` (pool size 10) were
  left alone; a run with `REGISTRY_POOL_SIZE` raised would answer a different question.
- **Load, not shape.** k6 sends the same agent and the same env, so the caches inside Postgres
  (index pages, plan cache) are warm and identical for every request; a mixed workload answers worse.
- **`resolve` writes.** Its own audit insert is inside the measured path, which is why the ledger size
  is pinned across levels. The number is not "signature verification time".

## The machine

```
CPU     Intel Xeon E5-2697 v2 @ 2.70GHz, 24 threads (12 cores, HT)
RAM     125 GB
Kernel  Linux 7.0.0-42-generic
Python  3.14.2 (uv)
DB      postgres:16-alpine in Docker, 127.0.0.1:5433
Server  docket 0.6.0, uvicorn single worker, 127.0.0.1
Load    grafana/k6:0.54.0 in Docker with --network host
```

Ten-year-old server silicon: a current laptop will beat these numbers, and a shared CI runner will
lose to them. Quote the table with the machine, or quote nothing.
