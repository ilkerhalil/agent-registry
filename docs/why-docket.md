# Why a registry? The argument behind docket

Most infrastructure exists because a specific question could not be answered at 2am. This document is
that question, the five answers teams usually give, why each one collapses, and what would have to be
true for a service to actually answer it. Read it before the README if you are deciding whether to
adopt docket; read it after if you are deciding whether to trust it.

## The question

Six months after the first agent ships, someone asks:

1. Which version is running in production right now?
2. What can that version reach — which tools, which data scopes?
3. Who owns it, and who approved the version that is live?
4. Can we prove what was live on the day of the incident?
5. If we decide at 03:00 that it must stop, how long until it actually stops?

None of these are hard questions about software. They are hard because the answers live in places
with no authority over the process: a wiki page, a Slack thread, a YAML file in a repo that was
edited after deploy, a dashboard that shows what happened but cannot decide what may happen.

Nothing is broken the day the question gets asked. The agent is running fine. What is broken is that
the answer has no power over the runtime, so the wrong version keeps running because nothing stops it.

> Agent sprawl is not a documentation problem. It is a runtime problem.

## The five answers that do not hold

**1. A wiki page or a spreadsheet.** The most common first attempt, and the one that decays fastest.
A list is a snapshot of intent, not a constraint on behaviour. It is wrong the moment someone deploys
a hotfix, and it is *confidently* wrong — which is worse than missing. It also cannot answer question
5 at all: no document can stop a process.

**2. Naming conventions and a CODEOWNERS file.** Encodes ownership in Git, which is genuinely useful.
But ownership is not permission. It says who should be asked, not what the process may reach, and it
gives no evidence that a version was evaluated before it went live.

**3. An API gateway with an allow-list.** Enforces *in-flight* calls: a tool call to an unlisted host
is refused. That is real enforcement, and docket composes with it — but it answers a different
question. The gateway says "this call is not allowed"; it cannot say "this process should never have
started, because the version it loaded was never promoted". By the time the gateway sees traffic the
agent is already running with whatever manifest it found.

**4. Observability and alerting.** Traces tell you what happened. They are the right tool for
understanding an incident and the wrong tool for preventing one: an alert that a retired version is
serving traffic is a report of a failure, not a refusal. Observability also cannot distinguish
"running an older, approved version" from "running an unapproved fork" unless something recorded what
approval means for that exact content.

**5. "We review every PR."** Human review is necessary and insufficient. It does not survive
hand-edited config in a deploy pipeline, it does not produce machine-checkable evidence, and it does
not scale past a handful of agents — reviewers approve what looks familiar. The failure mode is not
a malicious change; it is a plausible one, approved at 18:40 on a Friday.

Every one of these fails at the same joint: **there is no artifact that binds (a) what the code is,
(b) what it may reach, (c) the evidence it was checked, and (d) the running process — with a
mechanism that makes disagreement impossible rather than impolite.**

## What must be true instead

Four properties, each of which sounds obvious until you try to satisfy it cheaply:

1. **The description is content-addressed.** Not a version number someone types: a hash over canonical
   content. Otherwise "v2.3.1" means whatever the last person to deploy it meant.
2. **The description is immutable.** A change is a new artifact, never an edit. The moment you allow
   `UPDATE`, the audit trail records intentions instead of facts.
3. **The decision to go live is gated on machine-checkable evidence.** "The eval passed" must be a
   signed, hashed document with case counts and a dataset hash, not a number in a PR comment.
4. **The runtime verifies rather than trusts.** A process must be unable to start from a manifest it
   cannot verify, and unable to keep running after the registry says stop.

A registry is the smallest service that satisfies all four. Not a bigger wiki (fails 3 and 4), not a
policy engine alone (has nothing to bind identity to), not a gateway (acts after the fact 4 covers).

## The three contracts, and the test that proves each

The argument above says what must be true. These are the three mechanisms that make it true, in the
order a bad change would hit them:

**1. The manifest is immutable.** An agent is one file: what it does, which tools it may call, which
data scopes it may reach, which team owns it, how it is evaluated, where a human must intervene. The
registry never updates it — a change is a new row with a new `manifest_hash` over canonical JSON, and a
Postgres trigger (`agent_version_manifest_immutable`) rejects any `UPDATE` touching `manifest_json`.
There is no "someone edited the config at 2am"; there is "a new version exists, here is its hash".
Rollback is not an edit either: it is promoting an older version, which writes an audit event like
everything else. *Proved by:* `tests/test_manifest.py`, `tests/test_schema_guards.py` (the trigger).

**2. The runtime verifies instead of trusting.** The signature covers `manifest_hash`, so the client
recomputes that hash from the manifest it actually received and only then checks the signature over it
— verifying the signature against a hash handed to you proves nothing. Expired copies are refused; a
manifest for another tenant or environment is refused; when the registry is unreachable the last
verified copy is used only until `expires_at`. *Proved by:* `examples/demo.py` step 6 (a manifest whose
scopes were edited after signing is rejected) and `examples/runtime_offline.py`.

**3. The audit trail cannot be rewritten.** Every register, version, validate, promote, freeze,
deprecate and retire writes an `audit_event` row; triggers reject `UPDATE` and `DELETE`. A correction
has to be a new event. The entries are chained into a Merkle tree, so a third party can check that a
row is inside the root the registry published (`GET /v1/transparency/proof`), and that nothing vanished
between two roots (`/consistency`). *Proved by:* `tests/test_schema_guards.py`, `tests/test_audit_pagination.py`,
`tests/test_transparency.py`.

And once between them: **the gate runs twice** — in your CI and again server-side at promotion —
because the first run happened on a machine you do not control. A caller saying "the gate passed" is
not evidence.

The costs of getting these wrong, and the cases where each cheaper version failed, are in
[building-it.md](building-it.md). That page is the reason to trust this one.

## Why not just extend something we already run?

| Candidate | What it genuinely gives you | Where it stops |
|---|---|---|
| **MLflow / model registry** | Model metrics, artifacts, lineage | No agent identity, no tool scope, no permission model, no retirement semantics, no runtime contract |
| **Kubernetes + ConfigMaps** | Distribution, rollout, secrets | Distributes config; no eval gate, no signature over content, no audit of *who allowed this version* |
| **API gateway / service mesh** | In-flight enforcement, mTLS, rate limits | Decides per call, not per version; cannot refuse a version that was never promoted |
| **Prompt/observability tools** | Traces, evals, cost dashboards | Record what happened; do not decide what may run |
| **A home-made script** | Exactly your workflow, today | No immutability, no signatures, no audit guarantee, and the second tenant breaks it |

docket borrows rather than invents: Postgres for state and the append-only audit ledger, HMAC or
cosign for signatures, object storage for eval artifacts, Prometheus for metrics. The only novel part
is the contract between them.

## The cost side, plainly

Adoption is not free, and pretending otherwise is how infrastructure gets abandoned:

- **One service and a database.** A container and a Postgres 16 instance. No message broker, no
  Kubernetes operator, no second control plane.
- **A manifest per agent.** Roughly 40 lines of YAML. The first one takes an hour because it forces
  answers to questions nobody had written down (which tools, which scopes, which team owns it).
- **An eval suite that produces evidence.** If you have none, the gate's second check will refuse
  your first promotion. That is the point — but it is work, and it must be planned as work.
- **A promotion step in your delivery flow.** `docket promote` instead of "deploy the branch". It adds
  a step and removes a whole class of incident.
- **Someone on call for the registry.** It sits in the start-up path of every agent: if it is down,
  agents start from their last verified cache until it expires. That dependency must be owned.

If those five costs are unacceptable, the honest answer is: use your gateway, keep a good README, and
accept that questions 1–5 stay unanswerable. docket is not a replacement for operational maturity; it
is a way to spend some of it on purpose.

## When not to use it

- **Fewer than ~3 agents, one team, no multi-tenant needs.** A manifest file plus code review is
  proportionate. Come back when the second team asks who owns what.
- **You do not control the runtime.** If the agent runs inside a vendor's SaaS, there is nothing to
  enforce; a registry becomes documentation with extra steps.
- **You cannot produce eval evidence and will not invest in it.** Half of the value is the gate; a
  registry with an unchecked gate is a version log.
- **A single deploy per quarter.** The cost of the promotion step outweighs the risk it removes.
- **You need sub-second, per-call authorisation.** docket decides at resolve time and bounds the
  stop window with a cache TTL (measured: 1587 ms with a 2000 ms TTL). Per-call policy belongs in a
  gateway or in a policy engine such as OPA in front of your tools.

## How you would know it failed

A design document that cannot be falsified is marketing. These are the signals that docket is not
doing its job, in order of how quickly they appear:

1. **Bypass rate > 0.** Any agent in production that did not `resolve` through the registry. One is
   enough; the contract is binary.
2. **Promotions without evidence.** If the gate can be skipped "just this once", it is already gone.
3. **Rubber-stamped approvals.** Four-eyes approval that always comes from the same pair within
   seconds is a formality: check the audit timestamps.
4. **A freeze that was never tested.** If nobody has run `docket freeze` in a drill, the 423 path is
   a hypothesis. The repo ships a measurement script for exactly this reason.
5. **Stale deployments.** A version active in prod whose `promoted_at` is older than the last three
   manifest changes means the registry is being read, not obeyed.

## Where the rest of the documentation fits

- [README](../README.md) — what it is, how to run it, and the measured evidence.
- [adoption.md](adoption.md) — a staged rollout: inventory first, gate second, enforcement third.
- [building-it.md](building-it.md) — what it took to make the contracts hold: the failure cases each
  one was built against, and what is still missing.
- [threat-model.md](threat-model.md) — what the signatures do and do not protect against.
- [operations.md](operations.md) — running it: backups, upgrades, migration discipline.
