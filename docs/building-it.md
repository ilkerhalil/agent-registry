# What it took to make the contracts hold

The README states the contracts as if they were designed. They were not; each one is the residue of
something that did not work first. This is the honest version — the version I would want to read
before trusting a project like this, because it tells you where the sharp edges are and which parts
were argued into existence rather than assumed.

If you have not read [why-docket.md](why-docket.md) yet, start there: it explains what problem the
contracts solve. This page is about the cost of solving it.

## 1. Signature verification was not integrity

The first runtime received a manifest and a signature, verified the signature against the
`manifest_hash` in the response, and continued. That check is worth almost nothing on its own,
because the signature covers *the hash*, not *the content*: an attacker who changes `data_scopes` and
leaves the hash field untouched passes it. The signature is valid; the manifest is not the one that
was signed.

The fix is two lines and one rule: recompute the hash over the manifest you actually received, compare
it to the hash you were told, and only then verify the signature over that hash.

```python
agent = runtime.resolve("claim-triage", env="prod")
agent.manifest_obj.data_scopes  # only reachable if the local hash matched
```

`examples/demo.py` step 6 still exists because of this mistake: it hands the runtime a manifest whose
scopes were edited after signing, and expects a refusal. If that step ever passes silently, the whole
project is decorative.

The same correction produced the failure modes people skip when they design from the happy path:

- **Registry unreachable** → the last verified copy from disk, for as long as its `expires_at` allows.
  After that, the agent refuses to start. Availability is not an excuse for running unverified code.
- **Expired copy** → refused, with the expiry in the message.
- **Manifest for another tenant or env** → refused, by comparing the response against the request.

Each has a test, not because it is hard to write, but because it is easy to forget.

## 2. A `success_rate` is a grade with no exam paper

The first gate check accepted a JSON with a suite name and a success rate. Anyone can type that. It
is the most confident-looking lie in the system, because a number with three decimal places reads as
measurement.

Now the gate demands the surrounding facts: case count, dataset hash, harness version, start and
finish timestamps with timezones that move forward, and per-suite counts that add up to the total. A
missing field fails the gate before any threshold is discussed.

Then the obvious next hole appeared: a complete-looking payload is still writable by hand. So the
payload can be signed — over the canonical form with the attestation field removed — and promotion
re-verifies what was stored. Editing the row in Postgres afterwards does not help.

What this still does not do: the registry does not run the evaluation. It guarantees provenance,
completeness, consistency and immutability. A team that writes a bad eval suite gets a signed bad
number. That limit is permanent, and pretending otherwise would be the beginning of the end of the
project's honesty.

## 3. An audit table I could edit was not an audit table

The obvious audit log is a normal table with a nice API and a `created_at`. It is also editable by
anyone with a database connection, and a log that *can* be edited eventually is — not always
maliciously, often by an operator fixing a mistake. The first "fix" turns the ledger from a record of
what happened into a record of what someone wished had happened.

The fix was not a policy. It was a Postgres trigger that rejects `UPDATE` and `DELETE` on
`audit_event`, so a correction has to be a new event that says "correction". The immutability of the
manifest got the same treatment: `agent_version_manifest_immutable` refuses an `UPDATE` that touches
`manifest_json`. Rules that live in code review checklists get skipped on the day of the incident;
rules in the schema get an error message.

## 4. A gate that runs only in CI is a rumour

The gate ran in CI first, and CI is a machine I do not control. A caller who says "the gate passed" is
reporting what happened somewhere else, with a manifest that may not be the one being promoted.

So promotion re-runs every check server-side, against catalogues and evidence read from the registry
rather than from the caller. That is also why the CI gate can stay honest without being trusted: it
exists to fail fast and explain, not to be the authority.

This is the design decision I would defend hardest, and the one people try to remove first, because it
means a promotion can fail in a deployment pipeline after passing its own CI. That failure is the
feature.

## 5. Permissions grow one YAML line at a time

Nobody writes a design document to grant themselves `salaries:write`. They add a line to a manifest and
continue, and the line survives because it looks like all the other lines.

That is why scope checking is against the **owning team's allow-list**, not against "does this scope
exist". In `examples/broken/scope-escape.manifest.yaml` a passing manifest is changed by exactly one
scope line, and the gate says one thing: `not allowed: ['salaries:write']`. A tool catalogue would not
have caught it; the tool is legitimate, the *reach* is not.

## 6. "Block the version" does not stop a running process

The natural emergency control is `:block`: mark a version unusable and watch new resolves fail. It
feels complete until you ask the question the design should start with — *what about the process that
is already running?* Blocking a version does nothing to a run in progress; it keeps calling tools
until its grant expires, which can be hours.

Freeze closed that gap in two places: `resolve` answers `423` for new runs immediately, and the SDK
polls a revocation cursor and checks it before every model call and every tool call. The bound is the
cache TTL, not the grant lifetime — measured on a live run at **1592, 1589 and 1593 ms** with a 2 s
TTL.

Two consequences I had to accept rather than engineer away:

- **The stop window is a configurable decision.** Lower the TTL and you poll more; raise it and the
  window grows. Saying "instant" would have been a lie.
- **Fail-closed has a cost.** If the registry is unreachable for longer than the stale window (30 s),
  a long run aborts instead of assuming it is still allowed. That is a deliberate availability trade,
  and it only became acceptable once the number was measured rather than argued.

## 7. Refusals told nobody why

A refusal that returns only `{error, message, detail}` and a log line technically reports a failure and
practically answers nothing: the operator still has to reconstruct which rule, which field, which actor,
at what time. Answering that from logs is how an afternoon disappears, and it is the moment the
operator's question turns out to be the product surface.

Every refusal now carries a `decision_id`, and `docket explain <id>` prints actor, tenant, path,
status, code and field-level detail. The record is diagnostic, separate from the audit ledger, and
prunable — because it answers "why" for the last weeks, not "what happened" for a compliance window.
Keeping those two kinds of evidence in one table would have made both worse.

## 8. What is still missing

- **No real load test in CI.** There is a k6 script, but the numbers in this repository are from
  functional runs, not from a sustained-load experiment.
- **The S3 artifact store is tested against a fake client.** It works, and it is not proven against a
  bucket under latency and partial failures.
- **Multi-region is configuration, not a design.** Region failover exists; read replicas and a
  documented failover runbook do not.
- **Freeze depends on cooperation.** A process that does not call the SDK is outside the contract;
  the answer to that is network policy, not more manifest.

## The one-sentence version

A manifest that cannot be edited, a runtime that verifies instead of trusting, and an audit trail that
cannot be rewritten — everything else in the registry exists to make those three true, and each of them
was learned by watching the cheaper version fail.

## Trying the failure cases yourself

```bash
docker compose up -d db
uv run python examples/demo.py               # step 6 is the tamper case from section 1
bash examples/gate_all.sh                    # 3 pass, 4 fail — both are the point
uv run python examples/runtime_offline.py    # no server: cache fallback, expiry, tamper rejection
```

`runtime_offline.py` is the argument in executable form: no database, no network, and the SDK serving a
cached copy, refusing an expired one, and rejecting a manifest whose scopes changed after signing.
