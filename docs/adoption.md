# Adopting docket without stopping the team

A registry that arrives as a big-bang mandate gets bypassed in week two. This is a staged rollout
where every stage is useful on its own, and each stage has an exit criterion and a rollback. Total
hands-on time: about a day, spread over three weeks.

**The order is deliberate.** Inventory first, because a registry with no agents in it proves nothing.
Gates second, because they need catalogs to check against. Enforcement third, because it changes how
agents start. Freeze drills last, because an untested emergency switch is worse than none — it makes
people believe they have one.

---

## Stage 0 — Inventory, no enforcement (≈1 hour)

Goal: every production agent is a row, and someone has answered "who owns this" out loud. Nothing is
blocked in this stage.

```bash
docker compose up -d db
uv run docket init-db                      # → schema applied
uv run docket doctor                       # → RESULT: OK before you continue
```

Start the service, then register what already exists:

```bash
REGISTRY_API_KEYS='{"pub-1":{"actor":"ci","roles":["publisher"],"tenants":["acme"]}}' \
REGISTRY_SIGNING_KEY='change-me-in-production' \
uv run docket serve --port 8100
```

```bash
curl -s -X POST localhost:8100/v1/agents \
  -H 'Authorization: Bearer pub-1' -H 'content-type: application/json' \
  -d '{"name":"claim-triage","tenant":"acme","owner_team":"claims",
       "purpose":"Routes incoming claims to a branch and a specialist"}' | jq .
```

Exit criterion: `docket agents` lists every agent you know about, and the ones missing from that list
are a decision someone made ("this one gets retired next month"), not an oversight.

**Rollback:** stop the container. No agent calls it yet.

---

## Stage 1 — The gate as a report, not a blocker (≈1 week)

Goal: find out what your manifests would have to say, without stopping anyone.

```bash
uv run docket gate --manifest agent/manifest.yaml \
                   --eval-result evals/latest.json \
                   --catalog-dir ./catalogs
```

Run it in CI with `continue-on-error: true` and collect the failures for a week. Expect three kinds,
and they are different problems:

| Failure | What it actually means | What to do |
|---|---|---|
| Unknown tool / model | The catalog is incomplete, not that the agent is wrong | Register the tools and models (`PUT /v1/catalogs/...`) |
| Missing eval evidence | You have evals but they are not a *document* | Wrap the harness output with `docket-evalkit`; this is the week's real work |
| Regression vs active | Your last promotion was never measured | Pick a baseline version deliberately, not the newest one |

Exit criterion: `docket gate` passes for the agents you intend to keep, with catalogs and eval
evidence you would defend in a review.

**Rollback:** delete the CI step. Nothing in production changed.

---

## Stage 2 — Promotion goes through the registry (≈1 week)

Goal: production runs versions that were promoted, and the runtime can prove it.

1. Promote through the API instead of deploying the branch:

```bash
curl -s -X POST localhost:8100/v1/agents/acme/claim-triage/versions/2.3.1:promote \
  -H 'Authorization: Bearer pub-1' -H 'content-type: application/json' \
  -d '{"env":"prod"}' | jq '{active, promotion_id, policy_hash}'
```

   The gate re-runs server-side. A client claiming "CI passed" is not trusted, because CI is where
   the manifest came from.

2. Point the runtime at the registry. In the agent process:

```python
runtime = AgentRuntime(
    base_url="http://registry:8100",
    api_key=os.environ["RT_KEY"],
    signing_key=os.environ["REGISTRY_SIGNING_KEY"],
    tenant="acme",
)
agent = runtime.resolve("claim-triage", env="prod")
```

   From here the process verifies the signature, re-hashes the manifest locally and refuses an expired
   or tampered copy. **The tamper test is worth running on day one** — `examples/demo.py` step 6 does
   it, and it fails loudly if verification is broken:

```
✓ SDK verified the signature · claim-triage@2.3.364
✓ tampered manifest rejected → manifest hash does not match the hash in the response
```

3. Enforce the gate on pull requests (remove `continue-on-error`).

4. Check it from the operator's side: open `/ui`, pick the agent, and confirm the version shown as
   active is the one you just promoted and that its promotion carries the approver you expect. If the
   page and the pipeline disagree, the page is right — it reads the registry, not the pipeline.

Exit criterion: `docket report` shows `"stale_active": 0` and every active deployment points at a
version whose `promoted_at` is after its manifest change.

**Rollback:** keep the old deploy path behind a flag for one week. Rolling back a version is itself a
promotion (`:rollback`), which writes an audit event — no exceptions.

---

## Stage 3 — Freeze drill (≈1 hour)

Goal: the emergency stop is measured, not assumed.

```bash
# in one terminal: a run that keeps calling the model
python examples/e2e_freeze.py        # in agent-runner

# in another: stop it
uv run docket freeze acme/claim-triage --reason "drill: credential rotation"
uv run docket frozen                 # → rows: `*` means the whole tenant
uv run docket unfreeze acme/claim-triage --request   # the owner team asks
uv run docket unfreeze acme/claim-triage --request-id 1   # a security operator confirms
```

What the drill must produce, in the runner's output:

```
attestation: outcome=aborted error_code=agent_frozen
Time to stop: 1587 ms after the freeze response.
```

If the number is larger than your tolerance, lower `revocation_ttl_seconds` in the SDK (default 2 s)
— the window is bounded by the cache TTL, by design, and it is the trade-off you are choosing.

Also drill **tenant scope** once: `docket freeze --tenant acme --reason "..."` stops every agent in
the tenant with one event, and unfreezing the tenant must leave an individual agent freeze in place.

Exit criterion: a written number (milliseconds) and a named person who owns the switch.

**Rollback:** `docket unfreeze --request`, then a security operator confirms with `--request-id`.

---

## After adoption: the questions the docs must keep answering

Once the registry is in the path, these are the operational questions that come up, each with the
command that answers it in this repo:

| Question | Where |
|---|---|
| Why was this request refused? | `docket explain <decision_id>` (every refusal returns one) |
| Why is this agent not starting? | `docket frozen`, then `docket explain --last` |
| What did this cost, per agent and model? | `docket cost --tenant acme` |
| Can this tool be removed yet? | `GET /v1/catalogs/tools/{name}/impact` |
| Which MCP server serves this tool, and is it still approved? | `GET /v1/catalogs/servers/{name}` |
| Did a tool change since we approved it? | `GET /v1/catalogs/tools/{name}/observations` |
| Which agents declare this skill, before I delete it? | `GET /v1/catalogs/skills/{name}/impact` |
| What does this skill require, and who owns it? | `GET /v1/catalogs/skills/{name}` |
| What does this agent's grant allow, in a language my gateway runs? | `GET /v1/agents/{tenant}/{name}/versions/{semver}/policy?format=cedar` |
| Which servers arrived from an upstream registry and are waiting for me? | `GET /v1/catalogs/servers` (`status: pending`), or `docket import-mcp --dry-run` |
| What changed on the day of the incident? | `GET /v1/export/audit?tenant=&since=&until=` |
| Is the install healthy? | `docket doctor` |
| Which rules allowed this promotion? | the promotion row's `policy_hash`, plus `docket policy export` |

## What adoption is not

- It is not a migration of existing agents. Stage 0 registers what runs today, unchanged.
- It is not a new deployment pipeline. It is one step added to the pipeline you have.
- It is not a security boundary for a compromised host. A process that ignores the SDK is a process
  that ignores the registry; the threat model says so plainly, and the answer to it is network
  policy, not a manifest.

Adoption fails in a specific, predictable way: stages 2 and 3 get skipped because stage 0 felt like
progress and the roadmap got busy. The registry then becomes a very well-structured inventory — which
is not nothing, but it is not the thing this project claims to be.
