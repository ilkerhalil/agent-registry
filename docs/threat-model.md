# Threat model

What the signatures, the immutability rules and the audit ledger actually protect against — and,
just as importantly, what they do not. A security document that only lists strengths is decoration.

**Scope:** the registry, the signed manifest a runtime receives, the grant, and the audit trail.
**Out of scope:** the host that runs the agent, the model provider, the tools themselves, and the
humans who approve things.

## The assets

| Asset | Why it matters | Where it lives |
|---|---|---|
| Manifest content | It decides which tools and data scopes a version may use | `agent_version.manifest_json` (immutable) + signature |
| Signing key | Anyone holding it can mint a manifest the runtime will accept | Env / KMS / file, never in the database |
| Grant | Short-lived proof that scopes were authorised for a run | Signed by the grant key (Ed25519), verified by the tool |
| Audit trail | The record of who allowed what | `audit_event`, append-only via trigger |
| Decision record | Why a request was refused | `decision`, prunable, diagnostic only |

## Attackers and what happens

### 1. Someone with write access to the agent repository

They can change the manifest and open a PR. They **cannot** make that change live: promotion re-runs
the gate server-side, and the gate reads the catalogs and eval evidence from the registry, not from
the PR. Result: a refused promotion with a `decision_id` explainable afterwards.

**Residual risk:** they can change the *code* the manifest describes. The registry binds a hash, not
a binary; supply-chain integrity of the image is your build system's job.

### 2. Someone who can modify the response in transit

The manifest is signed over `manifest_hash`; the runtime re-hashes the canonical manifest and compares.
Editing `data_scopes` in flight breaks the hash even though the signature still verifies. This is the
exact case `examples/demo.py` step 6 reproduces.

**Residual risk:** with the HMAC backend the shared secret is also able to *produce* signatures. Use
cosign if the runtime host is less trusted than the registry host.
See “Choosing a backend” below.

### 3. Someone who can read the audit trail's database

They cannot quietly rewrite history: a Postgres trigger rejects `UPDATE` and `DELETE` on
`audit_event`. The transparency log links entries into a Merkle tree, and
`GET /v1/transparency/root` / `/proof?audit_id=` / `/consistency?from_size=` let a third party
verify that a row is in the tree the registry published — a deleted row breaks consistency between
two published roots.

The tree's complete subtrees are stored in `transparency_node` (append-only, trigger-guarded) so a
request does not re-read the ledger; the head leaf is re-derived from `audit_event` every time and a
mismatch answers `503 transparency_log_diverged`. **Rewriting a row in the middle** of the ledger is
not noticed by the root alone — it is caught by an inclusion proof checked against that row's own
leaf hash (the `/proof` response carries both), or by comparing the exported JSONL.

**Residual risk:** someone with superuser rights can disable the trigger or restore an older dump.
The answer is the exported JSONL (`GET /v1/export/audit`, `docket archive-audit`) shipped to storage
you do not administer from the same account. That is an operational control, not a code one.

### 4. A runtime that ignores the SDK

The registry is authoritative only for processes that ask. An attacker who can run arbitrary code on
the host can read the cached manifest directly and skip verification.

**Mitigation, and its limit:** network policy (the agent can reach tools and models, but not the
registry's database), and the admission webhook for Kubernetes pods. If your hosts are not
constrained, no manifest scheme saves you — this is the honest boundary of the design.

### 5. A frozen agent that keeps running

Freeze stops new runs immediately (`423`) and running ones within the SDK's cache TTL — measured at
~1.6 s with a 2 s TTL. A process that never polls is not stopped.

**Mitigation:** keep the TTL low for high-criticality agents; the SDK fails closed when the cache is
stale beyond `revocation_max_stale_seconds` (30 s) while the registry is unreachable. Both knobs are
explicit so the window is a decision, not a surprise.

### 6. A compromised registry process

It can sign anything and read everything. The registry is a trust anchor; treat it like a CA.

**Mitigation:** run it with the smallest key it needs, keep the signing key in a secret manager or
KMS-backed environment, rotate with `REGISTRY_SIGNING_KEYS` (new kid active, old kids still verifying)
and watch for `kid` changes in the access log. Detection, not prevention: a compromised CA is a
recovery problem.

### 7. A forged eval result

The gate requires completeness (case counts, dataset hash, harness version, timestamps) and, when
`EVAL_REQUIRE_ATTESTATION=true`, a signature over the canonical payload. A hand-typed `success_rate`
fails check 2.

**Residual risk:** the attestation proves *who produced* the number, not that the number is right.
A team that writes a bad eval suite gets a signed bad number. The gate checks provenance and
internal consistency; it cannot check whether the test cases resemble production.

### 8. Cross-tenant access

Tenant isolation is enforced in the service layer, not only by query filters: `resolve` refuses to
cross a tenant boundary even for a wildcard key, and every governance route calls `require_tenant`.
Reads of another tenant's decision record are `403`.

**Residual risk:** a bug in a new route that forgets `require_tenant`. `tests/test_catalog_tenancy.py`, `tests/test_decisions.py` and the freeze tests
exist to catch exactly that class of regression.

### 9. An MCP server that changes a tool after approval

Approval is a statement about a *schema*, not a name. The same `search` tool can be re-deployed with
`all_tenants` added to its parameters and the agent that calls it keeps its approved manifest, its
grant and its scopes; only the thing on the other end of the call is different. This is the rug-pull,
and it is the one risk that the manifest cannot express, because nothing in the manifest changed.

What the machinery does: the approval carries `schema_hash`, the gate's `tool_scopes` check refuses an
agent whose declared scope does not cover what its tools demand, the runtime compares the live schema
against the approved hash before it writes its lock and refuses every tool on a mismatch, and — since
observations exist — the runtime also *reports* what it read, so a mismatch that happens after the last
lock write lands in the audit trail (`tool.schema_drift`) and fires the webhooks instead of waiting to
be discovered.

**Residual risk:** three, precisely:

1. *A lying runtime.* Observations are evidence the runtime offers about itself. A compromised runtime
   can report the approved hash while calling the new tool. The registry can refuse what it is told and
   detect disagreement, not inspect the process.
2. *A revoked server that keeps serving a running agent.* Check 7 (`tool_server`) now refuses to
   promote a manifest whose tool is served by an unregistered or revoked server, and re-registering one
   requires the publisher role. But a gate runs at promotion, not on every call: a version promoted
   while the server was approved keeps running after the revocation, and a re-registered server may
   present a new fingerprint without anything comparing it to the old one.
3. *First approval.* Nothing compares the schema you approve to the one described in the PR. A reviewer
   who approves `sha256:…` without reading the tool's parameters has approved a name.
4. *A poisoned upstream catalogue.* `import-mcp` trusts the registry it points at. An attacker who
   controls the URL, the network path, or the upstream registry itself can add a server entry; it
   arrives as `pending`, so it cannot promote anything, but it does occupy the name and it appears in
   the catalogue a reviewer reads. The fingerprint fixes which text was imported, not who wrote it —
   the review of `PUT /v1/catalogs/servers/{name}` is the only place authorship is judged.
5. *A skill whose prompt nobody reads.* Checks 9 and 10 prove the skill exists and that its scopes are
   declared; they say nothing about its text. A skill whose instructions contradict the human gate can be
   owned, approved and scope-correct. Treat `PUT /v1/catalogs/skills/{name}` as a code review: the
   catalogue records accountability, not safety.

## Choosing a signing backend

| | HMAC (`REGISTRY_SIGNING_KEY`) | Cosign (`SIGNING_BACKEND=cosign`) |
|---|---|---|
| What the verifier needs | The shared secret | Only the public key |
| Blast radius if the runtime host leaks | Attacker can sign manifests | Attacker learns nothing usable |
| Setup | Trivial | `cosign generate-key-pair` |
| Rotation | `REGISTRY_SIGNING_KEYS` with kid map | New key pair, publish new public key |
| Recommendation | Single trust domain, everything you run | Multi-party, or runtimes you do not fully control |

Both implement the same `sign`/`verify` interface; switching does not change application code, only
configuration. Grants use a separate Ed25519 key so a tool can verify a grant without being able to
mint one.

## Replay and expiry

- A resolved manifest carries `expires_at`. The SDK refuses an expired manifest even if the signature
  is valid, and falls back to its on-disk copy only until that timestamp.
- Grants are short-lived and scope-bound; `require_scopes` checks the grant's audience and identity,
  so a grant for `acme/claim-triage` cannot be replayed against another agent.
- `POST /v1/agents/{tenant}/{name}/attest` records what the runtime actually loaded, which is the
  signal that catches “resolved one version, ran another”.

### 10. Webhook delivery pointed inward

A webhook URL is operator-supplied egress from the server. Registration requires the `security` role
and an `http(s)` URL, and delivery refuses link-local addresses (`169.254.0.0/16`, `fe80::/10`,
cloud metadata) and HTTP redirects unless `WEBHOOK_ALLOW_LINK_LOCAL=true` is set.

**Residual risk:** a security operator can still register any other destination the worker can
reach — private service addresses included, because self-hosted receivers usually live there. Pair
webhooks with a network egress policy; the registry cannot know which internal hosts are legitimate.

### 11. A caller that lies about the subject

`resolve` and `attest` accept an optional `subject_type` (`customer|employee|system`) + anonymised
`subject`; the pair is stored in the audit detail and on `runtime_attestation`, the caller's token is
never accepted (`token` in the body or query is a 422) and the pair is tenant-checked like any other
write.

**Residual risk:** until the identity provider issues delegated tokens (RFC 8693 `act`/`may_act`,
see `docs/plans/2026-12-18-token-exchange-spike.md`), the subject is what the calling runtime
*claims*, not what the IdP proved. Treat it as "who the run says it was on behalf of", and treat
"who it actually was" as the caller's actor alone.

### 12. A gateway that keeps a stale freeze or skips a rule

`docket.gateway.GateCheck` is the reference adapter: it polls `/v1/revocations` on a TTL cache,
answers 423 for a frozen agent or tenant, 403 for a grant for the wrong tool/agent/scope or a policy
denial, and 503 once the registry has been unreachable for `max_stale_seconds`. The context keys it
passes (`tainted`, `batch_records`, `pilot_group`, `approval_ids`) are the ones the exported Cedar/Rego
policy reads.

**Residual risk:** the cache is per process — a freeze is unseen for up to `ttl_seconds`; and
`GateCheck` carries the contract, not the engine: the taint signal, the policy decision and the
scope metadata all come from the gateway. A gateway that never calls `decide`, or renames a context
key, silently enforces less than the exported policy describes.

## What is deliberately not defended

- **A malicious model provider.** The registry cannot make the model honest.
- **Prompt injection through data.** Tool scopes bound the blast radius; they do not sanitize
  content.
- **Insider with production database superuser.** Detected by exports, not prevented by schema.
- **Denial of service.** There is a body-size limit and an in-process rate limiter, sized for a
  single node. A real deployment puts this behind an ingress.

## Reviewing this document

If you deploy docket, the useful question is not “is it secure” but *which line of this table is
false in our environment*. Every claim here maps to a test or a command in the repository; the ones
that map only to an operational control are labelled that way on purpose.
