# Decision records and freeze — implementation plan

> Two features that turn existing machinery into demonstrable claims: **every refusal gets a
> retrievable reason** (`explain`), and **a frozen agent stops running** (`freeze` + revocation
> cursor), with the stop measured rather than asserted.

**Goal:** `docket explain <decision_id>` and `docket freeze <tenant>/<name>` work end to end, the
freeze reaches a *running* agent in bounded time, and both leave audit trail + tests.

**Non-goals:** policy-language rewrite, per-call revocation for third-party runtimes, UI. The MCP
gateway and TS SDK stay out of this change.

**Order:** A (explain) first — it is additive and low-risk. B (freeze) second — it touches
`resolve`, the SDK and the runner, so it lands on a green `explain` baseline.

---

## Shared design

Both features are **append-only records with a read path**, not new state machines:

| Feature | Table | Write | Read |
|---|---|---|---|
| Explain | `decision` | exception handler in `create_app` | `GET /v1/decisions/{id}`, `docket explain` |
| Freeze | `revocation_event` | `:freeze` / `:unfreeze` routes | `GET /v1/revocations?since=`, SDK cache, runner guard |

Neither table gets an audit trigger: `decision` is diagnostics (prunable), `revocation_event` is
operational state whose *meaningful* transitions are also written to `audit_event`
(`agent.freeze`, `agent.unfreeze`) so the transparency log covers them.

---

# Part A — `explain`: decision records

**Why:** today a refusal returns `{error, message, detail}` and nothing else. The operator cannot
answer "which rule, which check, which field, at what time, for whom" without log archaeology. A
`decision_id` in every refusal plus a retrieval endpoint turns that into one command.

## Task A1 — schema

**Files:** create `sql/016_decision.sql` (idempotent, applied by `db.init_schema()` in sorted order).

```sql
CREATE TABLE IF NOT EXISTS decision (
  id          text PRIMARY KEY,
  ts          timestamptz NOT NULL DEFAULT now(),
  actor       text NOT NULL,
  tenant      text,
  method      text NOT NULL,
  path        text NOT NULL,
  status      integer NOT NULL,
  code        text NOT NULL,
  message     text NOT NULL,
  detail      jsonb,
  request_id  text,
  source_ip   text
);
CREATE INDEX IF NOT EXISTS decision_ts_idx ON decision (ts DESC);
CREATE INDEX IF NOT EXISTS decision_tenant_ts_idx ON decision (tenant, ts DESC);
```

**Verify:** `uv run docket init-db` then
`psql … -c "\d decision"` shows the table and both indexes.

## Task A2 — store layer

**Files:** create `src/agent_registry/store/decisions.py`, export from `store/__init__.py`.

```python
def insert_decision(*, decision_id, actor, tenant, method, path, status, code, message,
                    detail=None, request_id=None, source_ip=None) -> None
def get_decision(decision_id: str) -> dict | None
def recent_decisions(*, tenant=None, limit=50) -> list[dict]
def prune_decisions(*, keep_days: int = 90) -> int
```

`insert_decision` uses `Jsonb(detail)` and `ON CONFLICT (id) DO NOTHING` so a retried request never
fails the response path.

## Task A3 — capture refusals in the exception handler

**Files:** `src/agent_registry/api/app.py` (handler at lines 40-45), `src/agent_registry/api/deps.py`
(store the principal on `request.state`).

- `_registry_error` builds `decision_id = "dec_" + secrets.token_hex(12)`, inserts best-effort
  (`try/except Exception: log.warning`), and adds `decision_id` to the JSON body. The refusal is
  returned even when the insert fails — losing the record is a degradation, not a policy change.
- Actor/tenant come from `request.state.principal` (set in `_principal`), falling back to `"anonymous"`
  and `request.path_params.get("tenant")`.
- Record `AuthError` refusals too: they are the most common "why was I rejected" question.

**Test:** `tests/test_decisions.py::test_refusal_returns_a_retrievable_decision` — POST an invalid
manifest, assert 422 body has `decision_id`, then `GET /v1/decisions/{id}` returns the same `code`
and the actor from the token.

## Task A4 — read endpoints

**Files:** `src/agent_registry/api/routes_governance.py` (or a new `routes_decisions.py` registered in
`app.py`).

- `GET /v1/decisions/{decision_id}` → the row, `404 decision_not_found` when absent. Roles: any
  authenticated principal, but `require_tenant` when the row has a tenant.
- `GET /v1/decisions?tenant=&limit=` → newest first, `limit` capped at 200.

**Test:** viewer token can read its own tenant's decision; a foreign tenant gets 403.

## Task A5 — CLI

**Files:** `src/agent_registry/cli.py`.

- `docket explain <decision_id>` — prints time, actor, method+path, status, code, message, detail
  (JSON, indented), request id.
- `docket explain --last` — the newest decision, for the "what just failed?" loop.

**Test:** `tests/test_cli.py` — insert a decision via the store, run `cmd_explain`, assert exit 0 and
that the code appears in captured stdout; unknown id → exit 1 with `decision not found`.

## Task A6 — prune

`docket decisions prune --keep-days 90` → prints how many rows were deleted. Refuses `--keep-days 0`
without `--yes` (a diagnostic trail is not something to wipe by typo).

---

# Part B — `freeze`: stop a running agent, and measure how long it took

**Why:** `:block` closes a version, but a running process keeps calling tools until its grant or
resolve cache expires. Freeze closes that window and produces the number that makes the governance
claim testable: *time from `docket freeze` to the run aborting*.

## Task B1 — schema (append-only events, state derived by a view)

**Files:** create `sql/017_freeze.sql`.

```sql
CREATE TABLE IF NOT EXISTS revocation_event (
  id      bigserial PRIMARY KEY,
  tenant  text NOT NULL,
  name    text NOT NULL,
  frozen  boolean NOT NULL,
  reason  text,
  actor   text NOT NULL,
  ts      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS revocation_event_tenant_name_idx ON revocation_event (tenant, name, id DESC);

CREATE OR REPLACE VIEW agent_freeze_state AS
SELECT DISTINCT ON (tenant, name) tenant, name, frozen, reason, actor, ts
FROM revocation_event
ORDER BY tenant, name, id DESC;
```

Freeze and unfreeze are two inserts; "who is frozen right now" is one indexed query on the view. No
`UPDATE`, so nothing can silently rewrite the history.

## Task B2 — store layer

**Files:** create `src/agent_registry/store/freeze.py`.

```python
def record_revocation(*, tenant, name, frozen, reason, actor) -> dict      # returns the row
def freeze_state(*, tenant, name) -> dict | None                           # latest event
def active_freezes(*, tenant=None) -> list[dict]
def revocations_since(cursor: int, limit: int = 500) -> list[dict]
def max_revocation_id() -> int
```

## Task B3 — service + resolve enforcement

**Files:** `src/agent_registry/service/resolve.py` (freeze check before the deployment lookup),
`src/agent_registry/service/freeze.py` (new), `service/__init__.py` exports.

- `freeze(tenant, name, reason, actor)` → 404 unknown agent, else record + audit `agent.freeze` with
  `detail={reason}` in the same transaction; returns `{frozen: true, tenant, name, cursor, frozen_at}`.
- `unfreeze(...)` → audit `agent.unfreeze`, same shape with `frozen: false`. Unfreezing an agent that
  is not frozen is a 409 `not_frozen` (an operator typo must not create a silent no-op).
- `resolve` raises `RegistryError(status=423, code="agent_frozen", detail={reason, frozen_at, actor})`
  when the view says frozen. **423, not 403**: the credential is fine, the resource is locked.
- `revocations(since)` → `{cursor, changes: [...]}` where `cursor` is `max(id)`.

**Tests:** `tests/test_freeze.py`
- freeze → resolve is 423 with the reason; unfreeze → resolve works again.
- freeze is tenant-scoped: freezing `acme/x` does not touch `globex/x`.
- audit contains `agent.freeze` with the reason, and the transparency root grows by one leaf.
- double unfreeze is a 409, and it does not add a second audit event.

## Task B4 — routes + CLI

**Files:** `src/agent_registry/api/routes_runtime.py` (or `routes_ops.py`), `cli.py`.

- `POST /v1/agents/{tenant}/{name}:freeze` body `{reason}`; roles `operator`, `security`.
- `POST /v1/agents/{tenant}/{name}:unfreeze`; same roles.
- `GET /v1/revocations?since=<int>&limit=`; roles `runtime`, `operator`, `security`.
- CLI: `docket freeze <tenant>/<name> --reason "..."`, `docket unfreeze <tenant>/<name>`,
  `docket frozen` (list), `docket revocations --since N`.

## Task B5 — SDK: cached revocation view

**Files:** `agent-registry-sdk/src/docket/runtime.py`.

```python
class AgentFrozen(RuntimeError): ...

# AgentRuntime
def revocation_cursor(self) -> int            # last seen
def refresh_revocations(self) -> int          # GET /v1/revocations?since=cursor, merge, update cursor
def is_frozen(self, agent: str) -> bool       # refresh when cache older than revocation_ttl
def assert_not_frozen(self, agent: str) -> None
```

- Cache is per-tenant (the runtime is constructed with a tenant). TTL from
  `revocation_cache_seconds` (default 2), so a long run sees a freeze without polling every call.
- A failed refresh must **not** fail the run silently: if the registry is unreachable and the cache
  is stale beyond `revocation_max_stale_seconds` (default 30), raise `AgentFrozen`("revocation state
  unknown") — fail-closed, same rule as an unverifiable manifest.

**Tests (SDK):** frozen agent raises; unfrozen passes; stale-cache-unreachable raises; TTL honoured
(second call inside TTL makes no HTTP request — assert on the fake registry's call count).

## Task B6 — runner: guard every choke point

**Files:** `agent-runner/src/docket_runner/context.py`, `runner.py`, `tests/test_freeze_run.py`.

- `RunContext.complete()` and `.call_tool()` call `self.runtime.assert_not_frozen(agent)` before doing
  work, i.e. before every model call and every tool call.
- On `AgentFrozen`: the span records `status="aborted"`, `error_code="agent_frozen"`; the run raises
  `RunAborted`; attestation is written with `outcome="aborted"`, `error_code="agent_frozen"` (the
  existing "attest even when the run aborts" rule).
- Journal row gets `status="error"` and no output, so a frozen run can never become an eval case.

**Test:** a fake registry that flips to frozen after the first model call; the second `complete()`
raises, and the journal row has `status=error`.

## Task B7 — measure the stop

**Files:** `examples/e2e_freeze.py` in `agent-runner` (new), referenced from the README later.

Sequence: serve → register → promote → start a runner with a slow target (sleep 200 ms per step) →
`docket freeze` from a subprocess → record the timestamp of the freeze response and the timestamp of
the abort → print `time to stop: X ms` and `steps completed before abort`.

**Verify:** the script exits 0 and prints a number below `revocation_cache_seconds * 1000 + 500`.
That number is the claim; it goes into the README and the site only after the script prints it.

**Done.** Three consecutive runs: `1592 ms`, `1589 ms`, `1593 ms` (200 ms per step, TTL 2 s), each
with `resolve` returning 423, the abort attested as `outcome=aborted / error_code=agent_frozen`, and
`:unfreeze` restoring `resolve 200`. The script unfreezes on start-up so a half-finished run cannot
poison the next one.

## Task B8 — docs

- `README.md`: a "Stopping an agent" section (freeze → 423 → time to stop), and the `explain` section
  under the gate/refusal story.
- `docs/publishing.md` untouched. `docs/article-three-contracts.md` untouched.
- Site: add the measured number only after B7 prints it; numbers must stay in sync across
  `index.html`, `en.html`, `deck/build.py`.

---

## Validation gates (run before any commit is called done)

```bash
uv run pytest -q -p no:warnings                  # suite green, count measured not carried
uv run ruff check . && uv run ruff format --check .
uv run mypy src/agent_registry
uv run python examples/demo.py                   # the full chain still prints ✓ per step
uv run python ../agent-runner/examples/e2e_real_registry.py
```

## Risks

- **Error-shape change:** adding `decision_id` to every refusal can break tests that compare the whole
  body. Fix the assertions, do not drop the field.
- **Resolver hot path:** the freeze check adds one indexed query per resolve. Acceptable; if it shows up
  in k6, fold the state into the existing `get_agent` query rather than caching in-process.
- **SDK/runner ordering:** SDK change must be pushed before runner/evalkit CI runs, or their checkouts
  fail with `AttributeError` on `assert_not_frozen`.
- **Fail-closed on stale cache:** a registry outage freezes long runs after 30 s. That is deliberate,
  and it must be documented as a limit rather than discovered in production.
