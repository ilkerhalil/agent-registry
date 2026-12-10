# docket — the registry for agents

[![CI](https://github.com/ilkerhalil/agent-registry/actions/workflows/ci.yml/badge.svg)](https://github.com/ilkerhalil/agent-registry/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-yellow.svg)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)](pyproject.toml)

**docket is a small service that makes "which agent is allowed to run, and with what access?" an answerable question.**

Agents multiply faster than anyone tracks them: copies of the same agent, versions with no owner,
no record of what data a given version could reach. A wiki page does not fix this, because a list
does not bind the runtime.

> Agent sprawl is not a documentation problem. It is a runtime problem.

This registry is the single source of truth the runtime is **forced** to obey: versions are immutable,
promotion is gated, resolution is signed, and the audit trail is append-only at the database level.

## How it fits together

```
   manifest.yaml ──► CI gate (8 checks) ──► registry ──► promote (gate re-runs server-side)
   in your repo                             │  immutable versions, deployments, audit
                                            │
   agent process ◄── verified manifest ◄── resolve ◄── signed response
                     runtime re-hashes      (HMAC or Cosign)
```

There is no escape hatch at any of the three joints:

| Contract | What it means | Why it cannot be bypassed |
|---|---|---|
| **Manifest** | What the agent is, what it may reach, how it is evaluated | Immutable: a change is a new row, never an `UPDATE`; `manifest_hash = sha256(canonical manifest)` |
| **Runtime** | Runs only what the registry resolved | Verifies the signature, re-hashes the manifest locally, refuses expired manifests, stops when the cache TTL runs out |
| **Audit** | Who promoted what, when | Postgres trigger rejects `UPDATE` and `DELETE` on `audit_event` |

## The suite

Four packages, one contract:

| Package | What it is |
|---|---|
| `docket-server` | This repo: control plane, API, audit ledger, gate CLI |
| `docket-sdk` | Client contract — manifest, signed resolve, grants, evidence (no server deps) |
| `docket-runner` | Runs an agent under a grant; MCP lock, journal, telemetry |
| `docket-evalkit` | Produces the eval evidence the gate accepts |

**Nothing is on PyPI yet.** The names `docket-*` are unclaimed and the wheels build and install
(`uv build --no-sources`), but publication waits on the PyPI trusted-publisher definitions. Until
then, install from the repo, not from the index. The exact steps, the tag order and the failure modes
are in [docs/publishing.md](docs/publishing.md).

The GitHub repositories keep their original names (`agent-registry`, `agent-registry-sdk`,
`agent-runner`, `evalkit`); the distribution names are `docket-*`. The CLI is `docket`
(`agent-registry` stays as an alias).

## Quickstart

```bash
docker compose up -d db          # Postgres 16 on 127.0.0.1:5433
uv sync --extra dev
uv run python examples/demo.py   # register → version → eval → promote → resolve → audit
```

Real output:

```
▸ 1. Register the agent
  ✓ agent registered

▸ 2. Version 2.3.364 (immutable manifest)
  ✓ manifest_hash sha256:ec1a896218a4f5a76…

▸ 3. Eval result + validation
  ✓ eval passed · success_rate 0.947

▸ 4. Promote (the gate re-runs server-side)
  ✓ active in prod

▸ 5. Runtime resolve — signed manifest
  ✓ version 2.3.364 · signature hmac-sha256:a93bce5793…

▸ 6. Runtime SDK verification
  ✓ SDK verified the signature · claim-triage@2.3.364
  ✓ tampered manifest rejected → manifest hash does not match the hash in the response

▸ 7. Audit trail (append-only)
  · version.promote              version
  · version.validate             version
  · version.create               version
  · agent.register               agent

Done: register → version → eval → promote → signed resolve → audit.
```

Step 6 is the one that matters. The runtime is handed a manifest whose `data_scopes` were changed
after signing. It recomputes the hash, sees the mismatch and refuses to run the agent. A signature
check alone would pass — the signature covers `manifest_hash`, so unless the content is re-hashed
locally, a tampered manifest still verifies.

## Examples

`examples/` ships three manifests that pass the gate and four that are built to fail — one per check,
so the gate's behaviour is something you can run rather than something you have to trust.

```bash
bash examples/gate_all.sh
```

```
PASS expected
examples/claim-triage.manifest.yaml                  PASS
examples/support-triage.manifest.yaml                PASS
examples/kb-rag.manifest.yaml                        PASS

FAIL expected — each one trips a different check
examples/broken/unknown-tool.manifest.yaml           FAIL
examples/broken/unregistered-model.manifest.yaml     FAIL
examples/broken/scope-escape.manifest.yaml           FAIL
examples/support-triage.manifest.yaml                FAIL

pass=3 fail=4
```

| Example | What it shows |
|---|---|
| `claim-triage` | Happy path: three tools, classifier + escalation model, human gate above a threshold |
| `support-triage` | Second domain: ticket creation, narrower scopes, stricter human gate |
| `kb-rag` | Retrieval-augmented answering: embeddings, one read-only scope, citation-grounding suite |
| `broken/unknown-tool` | Fails check 4 — calls a tool nobody registered |
| `broken/unregistered-model` | Fails check 5 — a shadow model in `model_policy` |
| `broken/scope-escape` | Fails check 3 — asks for a scope its team may not have |
| `broken/low-eval.json` | Fails check 2 — success rate below the manifest's own threshold |
| `runtime_offline.py` | The SDK with no registry: cache fallback, expiry, tamper rejection |
| `http_walkthrough.sh` | The same lifecycle over plain HTTP with `curl` and `jq` |

`tests/test_examples.py` keeps them honest: a gate rule change fails the suite instead of quietly
turning the examples into wrong documentation.

## Running the service

```bash
docker compose up -d db
uv run docket init-db

REGISTRY_API_KEYS='{"pub-1":{"actor":"ci","roles":["publisher"],"tenants":["acme"]},
                    "rt-1":{"actor":"runtime","roles":["runtime"],"tenants":["acme"]},
                    "sec-1":{"actor":"sec","roles":["security"],"tenants":["*"]}}' \
REGISTRY_SIGNING_KEY='change-me-in-production' \
uv run docket serve --port 8100
```

Interactive API docs: <http://127.0.0.1:8100/docs>

Or run the whole stack in containers (export `REGISTRY_SIGNING_KEY` and `REGISTRY_API_KEYS` first):

```bash
docker compose up -d --build   # db + app → http://127.0.0.1:8100/ui
```

Every endpoint except `/healthz` requires `Authorization: Bearer <key>`. The actor and its roles come
from the key, never from a client-supplied header.

For an Identity Provider, set `OIDC_ISSUER`, `OIDC_AUDIENCE` and either `OIDC_JWKS_URL` or
`OIDC_HS256_SECRET`; the `sub`, `roles` and `tenants` claims become the principal. Behind a trusted
mTLS-terminating proxy, `TRUST_CLIENT_CERT_HEADER=true` accepts
`X-Client-Cert-Subject/Roles/Tenants` — the proxy must overwrite those headers.

### Endpoints

```
POST /v1/agents                                register an agent
POST /v1/agents/{tenant}/{name}/versions       new immutable version
POST /v1/grants/verify                         verify a grant without the signing key
GET  /v1/keys                                  grant public keys (JWKS)
GET  /v1/agents/{tenant}/{name}/versions/{v}/eval   eval evidence + artifact
POST /v1/agents/{tenant}/{name}/versions/{v}:validate
POST /v1/agents/{tenant}/{name}/versions/{v}:promote
POST /v1/agents/{tenant}/{name}/versions/{v}:rollback
POST /v1/promotions/{id}/approve               second-actor approval (four-eyes)
POST /v1/agents/{tenant}/{name}/versions/{v}:deprecate
POST /v1/agents/{tenant}/{name}/versions/{v}:retire
POST /v1/agents/{tenant}/{name}:retire          retire the whole agent
GET  /v1/agents/{tenant}/{name}/resolve?env=&region=&routing_key=  signed resolve
POST /v1/agents/{tenant}/{name}/attest         runtime reports the version it loaded
GET  /v1/agents?tenant=&owner=&stale=&limit=&offset=  inventory (agents + total)
GET  /v1/audit?object_type=&object_id=         audit trail (cursor + time filters)
GET  /v1/export/audit?tenant=&since=&until=    compliance export (JSONL)
GET  /metrics                                  Prometheus text format (security role)
PUT  /v1/catalogs/tools/{name}?tenant=         register a tool (publisher/security)
PUT  /v1/catalogs/models/{name}?tenant=        register a model
PUT  /v1/catalogs/teams/{name}?tenant=         team, on-call, allowed scopes
GET  /v1/catalogs/tools|models|teams?tenant=   read the catalogues (tenant + global)
GET  /v1/catalogs/{tools|models}/{name}/impact which active agents use it
PUT  /v1/policies/{name}?tenant=               policy-as-code rules (security)
GET  /v1/policies?tenant=                      active policies
PUT  /v1/webhooks/{name}?tenant=               lifecycle webhook subscription (security)
GET  /v1/webhooks?tenant=                      subscriptions (secrets never returned)
GET  /ui                                       read-only inventory page
GET  /healthz                                  liveness
GET  /readyz                                   readiness (database ping)
```

### Runtime side

```python
from agent_registry.runtime import AgentRuntime

runtime = AgentRuntime(
    base_url="http://127.0.0.1:8100",
    api_key="rt-1",
    signing_key=os.environ["REGISTRY_SIGNING_KEY"],
    tenant="acme",
)

agent = runtime.resolve("claim-triage", env="prod")
agent.manifest_obj.data_scopes  # what this version may actually reach
```

If the registry is unreachable, the SDK falls back to the last verified copy on disk — but only until
its `expires_at` passes. Expired, unsigned or tampered: the agent does not start.

A dependency-free TypeScript client lives in `sdk/typescript/`: it re-hashes the manifest, verifies
the signature and grant, and rejects identity or audience mismatches. Run its tests with
`node --experimental-strip-types --test sdk/typescript/test/*.test.ts` (Node 22+).

## The gate — 8 checks

The same gate runs in your CI and again **server-side on promotion**. A client claiming "the gate
passed" is not trusted.

| # | Check | It stops |
|---|---|---|
| 1 | Manifest schema valid | malformed manifests reaching production |
| 2 | Eval evidence complete — case counts, dataset hash, harness version, timestamps — and signed when the deployment requires it | a `success_rate` typed by hand |
| 3 | Eval thresholds met, no regression against the active version | "it feels better" promotions |
| 4 | `data_scopes` ⊆ owning team's allow-list | a version quietly widening its access |
| 5 | Every tool is in the tool catalogue | agents calling tools nobody owns |
| 6 | Every model in `model_policy` is in the model catalogue | shadow models |
| 7 | Owning team defined, on-call known | orphaned agents with no one to page |
| 8 | No scope conflict with the active version | two versions fighting over the same scope |

Run it locally, exactly as CI does:

```bash
uv run docket gate --manifest examples/claim-triage.manifest.yaml \
                           --eval-result examples/claim-triage.eval.json
```

```
[PASS] manifest_schema  claim-triage@2.3.1
[PASS] eval_evidence    300 cases · sha256:7b1e4c9a2f8d35… · docket-evalkit-0.1.0 · unsigned, not required
[PASS] eval             0.947 ≥ 0.920
[PASS] data_scopes      all scopes allowed
[PASS] team             on-call: hasar-nobet
[PASS] tools            all tools registered
[PASS] models           all models registered
[PASS] scope_conflict   no conflict

RESULT: PASS
```

### Policy as code — and CI sees the same rules

The gate is data-driven at the policy layer: rules live in the `policy` table (versioned, hashed,
tenant-scoped, `*` for global) and are evaluated **on promotion**. CI can evaluate the identical set
by exporting it:

```bash
$ uv run docket policy export --out policies.yaml     # from the registry
exported 1 policy(ies) to policies.yaml

$ uv run docket gate --manifest examples/claim-triage.manifest.yaml \
                     --eval-result examples/claim-triage.eval.json \
                     --policy policies.yaml
...
[PASS] policy           ok (sha256:17ebc2e5…)
RESULT: PASS
```

Two policies, one unchanged manifest — the gate answers differently:

```
$ ... --policy permissive.yaml        # max_budget_usd_per_task: 1.0
[PASS] policy           ok (sha256:35b52ad4…)
RESULT: PASS

$ ... --policy strict.yaml            # min_success_rate: 0.99
[FAIL] policy           success_rate 0.947 is below policy minimum 0.99
RESULT: FAIL
```

Rules: `require_human_gate_for_criticality`, `max_budget_usd_per_task`, `max_latency_p95_ms`,
`deny_tools`, `allow_tools`, `deny_models`, `max_data_scopes`, `min_success_rate`,
`require_attestation`, `required_approvals_for_criticality`.

- **A typo cannot become a silent no-op.** `max_budget_usd_per_taskk` is refused at write time
  (`422 invalid_policy`, listing the known rules) and by the CI gate (exit 2), because a rule that
  never matches is worse than a rule that fails.
- **No evidence is not a pass.** `min_success_rate` with no eval result fails closed:
  `policy requires success_rate >= 0.9 but no eval result exists`.
- **The decision remembers its rules.** A promotion row carries `policy_hash` (the combined hash of
  the active set), and the promote response returns it, so "which policy allowed this?" survives the
  next policy edit.
- Policy is tenant-scoped and additive: a tenant's rules apply alongside the global ones, and only
  `required_approvals_for_criticality` can raise a requirement, never lower it.

### Eval evidence — a number is not proof

A bare `success_rate` can be typed by anyone, so the gate demands the surrounding facts as well:

```json
{
  "suite": "claim-triage-v4",
  "success_rate": 0.947,
  "total_cases": 300,
  "dataset_hash": "sha256:7b1e4c9a2f8d35e60c1b7a94d2f8e31c…",
  "harness_version": "docket-evalkit-0.1.0",
  "started_at": "2026-11-14T09:12:03Z",
  "finished_at": "2026-11-14T09:41:27Z",
  "suites": {
    "regression-core": {"passed": true, "success_rate": 0.95, "total_cases": 150},
    "adversarial":     {"passed": true, "success_rate": 0.944, "total_cases": 150}
  }
}
```

Every field is required, timestamps must carry a timezone and move forward, and the per-suite case
counts must add up to `total_cases`. Missing evidence fails the gate before any threshold is
discussed — and because the payload is stored content-addressed, the evidence cannot be edited
afterwards.

**Signing it closes the remaining hole.** A number you accept on trust is a number anyone can write;
an attestation makes the producer prove it holds the key:

```python
from agent_registry.eval_attestation import build_attestation
from agent_registry.signers import get_signer

payload = {..., "suite": "claim-triage-v4", "success_rate": 0.947}
payload["attestation"] = build_attestation(payload, get_signer(settings))
```

The signature covers the canonical payload with the `attestation` field removed, so changing a single
digit afterwards breaks it — including at promotion time, when the gate re-verifies what was stored.
Turn enforcement on for production deployments:

```bash
EVAL_REQUIRE_ATTESTATION=true uv run docket serve
uv run docket gate --manifest ... --eval-result ... --require-attestation
```

What this does **not** do: the registry still does not run evaluations. It guarantees that the
evidence is complete, self-consistent, bound to the manifest's suite, immutable, and — when signing
is required — produced by a holder of the signing key. If you need the gate to be the evaluator, that
is a different product; see the note in `PLAN.md`.

## Why a refusal, and how long a freeze takes

Two questions an operator asks after an incident, and both have a machine-readable answer.

**Why was this refused?** Every refusal — schema validation, auth, a gate check, a frozen agent —
returns a `decision_id` and is stored:

```bash
$ curl -s -X POST localhost:8100/v1/agents -H "Authorization: Bearer pub-denizbank" -d '{}' | jq -r .decision_id
dec_<12 hex>
$ uv run docket explain dec_<12 hex>
2026-12-10T10:02:02Z  422  invalid_request
  actor   ci-bot
  tenant  denizbank
  request POST /v1/agents  (request_id <hex>)
  message request body failed validation
  detail
  {"fields": [{"loc": "body.name", "msg": "Field required"}]}
```

Ids and cursors differ per run; the fields above are what the commands print. The record carries
actor, tenant, path, status, code and the field-level detail. `docket explain --last`
is the "what just failed?" loop; `docket decisions prune --keep-days 90` is the retention knob. It is a
diagnostic trail, separate from the audit ledger and its Merkle proofs.

**How fast can an agent be stopped?** `:freeze` is append-only and it is enforced in two places:

```bash
$ uv run docket freeze denizbank/claim-triage --reason "prompt injection in the wild"
frozen denizbank/claim-triage · cursor <n> · resolve now returns 423
$ curl -s localhost:8100/v1/agents/denizbank/claim-triage/resolve -H "Authorization: Bearer runtime-denizbank" | jq -r '.error, .detail.reason'
agent_frozen
prompt injection in the wild
```

- **New runs** stop immediately: `resolve` returns `423` (the credential is fine, the resource is
  locked), with the reason, who froze it and when. `docket freeze --tenant acme --reason "..."` is the
  same switch at tenant scope: one event, every agent in it answers `423 tenant_frozen`, and
  `:unfreeze` at tenant scope never lifts an individual agent's freeze.
- **Running agents** poll `GET /v1/revocations?since=<cursor>` through the SDK and check the cached
  answer before **every** model call and every tool call. The bound is the cache TTL — 2 s by default —
  not the grant lifetime. Measured: `agent-runner/examples/e2e_freeze.py` froze a live run three times
  and it stopped in **1592, 1589 and 1593 ms**, 200 ms per step. `:unfreeze` is another event on the same cursor, so recovery needs no redeploy.
- **Fail-closed:** a run that has been going while the registry stayed unreachable for 30 s aborts with
  `AgentFrozen` rather than assuming it is allowed.
- The abort is attested: `outcome=aborted`, `error_code=agent_frozen`, and a frozen run is written to
  the journal as `status=error`, so it can never become an eval case.

Both transitions (`agent.freeze`, `agent.unfreeze`) are audit events, so they land in the transparency
log like any other state change.

### `docket doctor` — what breaks before it breaks

A fresh install fails in boring ways: no signing key, a migration that never ran, a freeze someone
forgot to lift. One command checks the three layers:

```bash
$ uv run docket doctor
[✓] signing_key          backend hmac, kid default
[✓] schema               18 migration(s) applied
[✓] frozen_agents        nothing is frozen
[✓] pending_promotions   no expired pending promotions

RESULT: OK
```

Exit code 1 with a `[✗]` line when something is wrong, so it belongs at the top of a deploy
pipeline. "Unknown" never counts as healthy: every check prints ✓ or ✗.

### Spend, from the same rows you attest

Every run attestation carries `cost_usd`, so the spend report is a query, not a second bookkeeping
system:

```bash
$ uv run docket cost --tenant acme
acme: $0.001074 over 8 run(s) · window 2026-12-04T11:42:06Z → 2026-12-10T10:23:11Z
  claim-triage-runner-e2e  fake-small               4 run  $0.000894
  claim-triage-freeze      fake-small               4 run  $0.000180
```

`GET /v1/spend?tenant=&since=&until=` returns the same numbers as JSON, grouped by agent and by model
(model read from the version's manifest, not guessed). Runs that reported no price are counted
separately (`unpriced_runs`) instead of being folded into the total as zero — the same rule as an
unpriced model refusing to run: unknown is not free.

## Signing: HMAC now, Cosign when you need it

Both backends implement the same narrow interface (`sign` / `verify`), so callers do not change.

```bash
# default: shared secret, fine for a single trust domain
REGISTRY_SIGNING_KEY='...' uv run docket serve

# Sigstore: the signer holds the private key, the runtime holds only the public key
cosign generate-key-pair --output-key-prefix ./cosign
SIGNING_BACKEND=cosign COSIGN_KEY_PATH=./cosign.key \
COSIGN_PUB_KEY_PATH=./cosign.pub COSIGN_PASSWORD=... uv run docket serve
```

With Cosign there is no shared secret to leak, and signatures travel with a Sigstore bundle.

### Grant keys and Kubernetes enforcement

Grants can be signed with a dedicated Ed25519 key, separate from the manifest key:

```bash
docket keys generate --kid k1 --dir ./keys
GRANT_SIGNING_KEY_PATH=./keys/k1.key GRANT_SIGNING_KEY_ID=k1 \
  uv run docket serve
```

Tools verify with the public key only — either `GRANT_PUBLIC_KEY_PATH=./keys/k1.pub` or
`GET /v1/keys` (JWKS). The private key never leaves the registry.

For Kubernetes, the validating admission webhook in `agent_registry.admission` rejects pods whose
annotations do not match the registry:

```
registry.io/agent          claim-triage
registry.io/tenant         denizbank
registry.io/env            prod
registry.io/version        2.3.1
registry.io/manifest-hash  sha256:...
```

Missing annotations, a resolve failure, or a version/hash mismatch deny the pod. The Helm chart in
`ops/k8s/helm/agent-registry` deploys the registry, the webhook and the webhook configuration;
enable enforcement per namespace with the `agent-registry.io/enforce=true` label.

## Why not just X?

| Instead of | Because it does not |
|---|---|
| **MLflow model registry** | Model metrics and artifacts, but no agent identity, tool scope, permission sets or retirement semantics |
| **Kubernetes ConfigMap** | Config distribution without an eval gate, signature or audit trail; anyone with write access ships anything |
| **A wiki page or spreadsheet** | A list does not bind the runtime — nothing stops a process from running an unlisted version |
| **Prompt/observability tools** | They record what happened, they do not decide what may run |

The registry borrows proven parts instead of inventing them: Postgres for state, object storage for
eval artifacts, cosign for signatures, Prometheus for metrics.

## Design decisions

- **Derived from Git, never hand-edited.** Changes arrive as PRs with a manifest; `manifest_hash` ties
  a version to its exact content. Allow manual edits and the audit trail stops meaning anything.
- **Versions are immutable.** No `UPDATE` on `manifest_json`; a change is a new row. `retired` never
  comes back — a rollback is a new version.
- **Promotion is transactional.** Gate re-check, state change, deployment row and audit event commit
  together or not at all.
- **Tenant isolation lives in the service layer,** not only in the query: `resolve` will not cross a
  tenant boundary even for a global key.
- **Eval results are content-addressed.** A validation stores `sha256(body)` in the database and the
  body in an artifact store; reading it back re-verifies the hash, so evidence cannot drift.
- **Regression is a gate, not a dashboard.** A new version may not drop more than
  `EVAL_MAX_REGRESSION` (default 0.02) below the active version's success rate.
- **Refusing is a feature.** Every unknown tool, unregistered model or missing owner fails closed.

## Tests

```bash
uv run pytest                                   # 365 tests pass; 6 skip (cosign/OTel absent)
uv run pytest --cov=src/agent_registry          # report; CI fails under 90%
COSIGN_BIN=$(command -v cosign) uv run pytest   # run the cosign tests too
```

The suite runs against its **own** database: `DATABASE_URL`'s name gets a `_test` suffix
(`agentregistry` → `agentregistry_test`), created on first run. This matters because every test
truncates all tables — pointing the suite at the demo database would erase it. The package refuses
to run against a name that does not end in `_test`, and `REGISTRY_TEST_DATABASE_URL` overrides the
target (same rule applies). The demo/e2e database is never touched.

365 tests pass, 6 skip, 93% line coverage, CI green on every push. Deliberately not split by marker:

- **Pure unit** — `manifest`, `signing`, `signers`, `states`, `gate`, `artifacts` with a fake S3 client.
- **Integration** — everything else against a real Postgres, schema applied per session, tables
  truncated between tests.
- **Test-database contract** — `test_dbtest.py` pins the derivation rule and proves a shared
  database is refused instead of truncated.
- **Real network** — `test_http_e2e.py` starts uvicorn on a free port and drives the runtime SDK over
  HTTP, covering auth headers, real JSON and the `urllib` path.
- **Concurrency** — `test_concurrency.py` fires simultaneous promotions and proves the partial unique
  indexes leave exactly one active version.

## Layout

```
src/agent_registry/
  manifest.py   schema, canonical JSON, sha256
  signing.py    HMAC-SHA256 sign/verify; kid-aware key rotation
  signers.py    signing backends: HMAC, Cosign (Sigstore bundle)
  store/        Postgres access (agents · versions · deployments · promotions ·
                audit · catalogs · policies · webhooks · metrics)
  service/      lifecycle rules, gate re-check, signed resolve, policies, webhooks
  api/          FastAPI routers (core · runtime · governance · ops) + deps/schemas
  runtime.py    client SDK: verify locally, grant, TTL cache, offline fallback
  grants.py     scope-bound short-lived grants + require_scopes
  admission.py  Kubernetes validating webhook (agent pod → registry)
  policy.py     policy-as-code evaluation
  crypto.py     webhook secret encryption (Fernet)
  middleware.py body size limit + in-process rate limiting
  observability.py request id, JSON access log, optional OpenTelemetry
  artifacts.py  content-addressed eval artifacts (filesystem + S3)
  gate.py       8 checks over catalogues + optional policy
  eval_result.py     eval evidence: required fields, consistency
  eval_attestation.py signed eval results (canonical hash + signature)
  ui.py         read-only inventory shell
  cli.py        serve, init-db, gate, agents, report, gc-artifacts, webhooks, archive
tests/          308 tests (unit, Postgres integration, real HTTP, concurrency, examples)
sdk/typescript/ dependency-free client (resolve + grant verification)
ops/            Prometheus alerts, Grafana dashboard, k6 load script
examples/       demo.py, example manifest + eval result
catalogs/       tools.yaml, models.yaml, teams.yaml
```

## Status

v0.2.0. The API and schema may still change between minor versions. Issues and design arguments are
welcome — especially about where a registry should *refuse* to be helpful.

## Further reading

- [The three contracts](docs/article-three-contracts.md) — why each contract exists and what it stops
- [agent-runner](https://github.com/ilkerhalil/agent-runner) — the runtime side: resolves this registry's
  signed manifest, dispatches only approved tools (MCP schema hashes included), meters the budget and
  attests each run

## License

MIT — see [LICENSE](LICENSE).
