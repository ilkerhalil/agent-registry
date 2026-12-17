# Changelog

`docket-server` ships to PyPI as well as Docker; it needs a database and a signing key, so the image
and the repository remain the normal way to run it. Versions here track the API contract the SDKs are
pinned to.

## 0.7.0

Two ways to hand the decision to someone who is not docket.

- **Agent Manifest v0.2 export.** `GET …/versions/{semver}/agent-manifest` (and `docket
  export-manifest`) signs the in-force version as a COSE_Sign1 document with `profile:
  "composition-only"`. `policy_bundle` is bound to the exported Cedar hash; `tool_manifest` is bound
  only when every tool has a schema in the catalogue, and everything a registry cannot see is named
  in `unbound_artifacts` rather than invented. A version that is not in force is refused with 409 —
  a signed record outlives the grant. Keys come from `docket keygen`; without one the endpoint says
  so (503) instead of generating a key per request. Signing and verification use the reference
  implementation (`agent-manifest`), and CI verifies our output with its `manifest verify`.
- **`target=agentcore` policy export.** The same grant as an Amazon Bedrock AgentCore Policy:
  `AgentCore::Action::"<Target>___<tool>"`, resource pinned to one gateway ARN, `principal`
  unconstrained because the gateway's authorizer owns caller identity. Tested by running
  `cedar authorize` on both targets — the decision, not the shape.

## 0.6.1

Two things the export and the console were wrong about.

- **The exported policy is now executed in CI**, not pattern-matched: `opa eval` runs the Rego and
  `cedar authorize` runs the Cedar, asserting the decision for the declared call, an undeclared tool,
  a missing scope, another version, another tenant, another `env`, and a version that is not in force.
  `tests/test_policy_semantics.py` skips (loudly, with `-rs`) when a binary is missing.
- **`/ui` told pending and revoked apart.** The servers table labelled everything that was not
  `approved` as "frozen" and had no `source` column, so a federated row looked hand-registered. It
  now shows `pending`/`revoked` and where the row came from (`manual` when source is NULL).
- `fetch_registry` drops entries that are not objects; before, a junk entry would reach `describe()`
  and raise `AttributeError` instead of being skipped.

## 0.6.0

The interop round, under the version it should have shipped as. Code is identical to 0.5.1: three new
capabilities (federation, policy export, IdP claim paths) plus the two fixes they pulled in. Semver
calls that a minor; cutting it as 0.5.0 and then 0.5.1 implied patches, which it never was.

- `docket import-mcp` — reads the official MCP Registry API or a `server.json`; every row lands
  `pending`; re-sync never resurrects `revoked` or silently keeps an approval on changed content.
- `GET /v1/agents/{tenant}/{name}/versions/{semver}/policy?format=cedar|rego` — the grant as a policy
  a gateway can enforce, `policy_hash` pinnable, deny-everything when the version is not in force.
- `GET /v1/catalogs/servers/{name:path}/impact` — the tools and active versions attached to a server,
  asked before revoking one; `{name:path}` so namespaced MCP names are addressable at all.
- OIDC claim paths (`realm_access.roles`, `org.tenants`), JWKS TTL/timeout, and a `docket doctor`
  finding that calls the IdP.

## 0.5.1

A federated server could not be approved, because its name contains a slash.

- **`{name:path}` on the server routes.** MCP registry names are namespaced (`io.github.user/name`).
  `%2F` is decoded before routing, so `PUT /v1/catalogs/servers/io.github.example%2Fclaims-kb`
  matched nothing and returned 404 — `import-mcp` wrote rows the API could not approve. PUT, GET and
  DELETE now accept a slash in the name.
- **`GET /v1/catalogs/servers/{name}/impact`** — which tools name this server, and which active
  versions declare those tools. The question to ask before revoking an imported server.
- `read_file` returns dicts only; a `server.json` array with a non-object entry no longer reaches the
  mapper.

## 0.5.0

The interop round: a catalogue that can be fed from outside, a grant that can be enforced outside,
and OIDC that speaks the dialects identity providers actually use.

- **`docket import-mcp`** — reads the official MCP Registry API (`/v0/servers`, cursor-paged) or a
  `server.json`, and writes `mcp_server` rows as **`pending`**. The gate accepts only `approved`, so a
  federated catalogue cannot approve itself. A re-sync never resurrects a `revoked` server; a changed
  fingerprint on an approved one is reported as `approved_untouched`, not silently re-approved.
  `sql/022_mcp_federation.sql` adds the `pending` status plus `source`/`source_url`/`imported_at`.
- **`GET /v1/agents/{tenant}/{name}/versions/{semver}/policy?format=cedar|rego`** — the manifest's
  capability as a policy for a gateway. Deterministic text, `policy_hash` pinnable in CI, and
  `forbid (principal, action, resource);` when the version is not in force. Audited as
  `policy.export`.
- **OIDC claim mapping** — `OIDC_ROLES_CLAIM` / `OIDC_TENANTS_CLAIM` accept dotted paths
  (`realm_access.roles`, `org.tenants`), and `docket doctor` now checks the JWKS endpoint, its key
  count and the configured claim names before traffic does.
- New gate message: a tool on a `pending` server fails as "which is pending approval", not as a
  generic status.

## 0.4.0

The skill round: a manifest can declare the packaged capabilities it uses, and the gate checks them
the way it checks tools.

- **`skills:` in the manifest** (`docket-sdk` 0.1.2). Empty `skills` stays out of `canonical_json`,
  so every manifest written before this release keeps its hash and its signature.
- **Two new gate checks — `skills` and `skill_scopes`** (ten → twelve). A skill the catalogue does not
  have fails by name; a skill whose `required_scopes` the manifest did not declare fails with
  `branch-router needs branches:write`. A catalogue entry with no `required_scopes` is not free.
- **`/v1/catalogs/skills`** (PUT/GET/DELETE, publisher or security; delete needs security) and
  `GET /v1/catalogs/{skills}/{name}/impact` — "who declares this skill" before you delete it.
- `catalogs/skills.yaml` ships in the wheel, `load_catalog_data` carries the registry's rows, and the
  UI's Catalogs tab grew a Skills table.
- `sql/021_skill_catalog.sql`: `docket init-db` creates `skill_catalog`; nothing is created by hand.

## 0.3.0

The MCP round: approval now covers a tool's schema, its server and its scopes, and the gate enforces
the server link.

- **An approval must say what it grants.** `PUT /v1/catalogs/tools/{name}` with a `schema_hash` and no
  `required_scopes` is `422 approval_incomplete`; the versioned catalogue can fill the gap for rows
  approved before the rule existed, but a tool that declares nothing anywhere fails closed.
- **New check `tool_server` (the tenth).** A tool whose catalogued MCP server is unregistered or
  revoked fails promotion, and `docket gate` says so by name.
- **MCP servers are objects.** `/v1/catalogs/servers` (PUT/GET/DELETE) records transport, endpoint,
  fingerprint and status; a tool naming an unregistered server is `422 unknown_server`.
- **Schema observations.** `POST /v1/catalogs/tools/{name}/observations` records what a runtime read,
  compares it to the approval, writes `tool.schema_drift` to the audit trail and returns `drifted`;
  `GET /v1/catalogs/tools` and the UI show the approved hash next to the observed one.
- `catalogs/servers.yaml` ships in the wheel, so a CI gate and a promotion read the same server list.

## 0.2.1

First release of `docket-server` on PyPI, and the reason it could not ship earlier: the wheel carried
no schema and no catalogs, so `docket init-db` failed for anyone who installed instead of cloning.

- `force-include` puts `sql/` and `catalogs/` inside the package; `db.schema_dir()` and
  `gate.catalogs_dir()` prefer the repo layout and fall back to the packaged copy, so the same code
  serves a clone and a `pip install`.
- A test asserts both the runtime lookup and the `force-include` lines — the failure only shows up
  after an install, where no test would ever reach it.
- The dependency is pinned (`docket-sdk>=0.1.1,<0.2`) instead of an unpinned name.
- Example eval evidence names the harness that ships (`docket-evalkit-0.1.1`) rather than a version
  that never existed.
- The quickstart's container path is verified end to end: `docker compose up -d --build` after
  generating a signing key, then `/healthz`, `/ui`, `docket doctor` and a resolve whose manifest hash
  and HMAC both check out.

## 0.2.0

The release where the registry became something an operator can hold.

- **`/ui`** — a page served by the API process itself: overview, one agent, frozen, refusals, audit,
  spend. No build step, no dependency, no embedded data; the browser calls the same endpoints with
  your key, and the page keeps it in `sessionStorage`. Read-only except freeze/unfreeze.
- **Read endpoints for one agent** — `GET /v1/agents/{tenant}/{name}` and its `/versions`,
  `/deployments`, `/promotions` twins, behind the `publisher` and `security` roles.
- **`docket agent <tenant>/<name>`** — the same answer in a terminal, `--json` for scripts.
- **Tenant-wide freeze** — freezing `tenant/*` stops every agent in it, and the SDK honours it in its
  revocation cache instead of waiting for the TTL.
- **`docket doctor`** — one command that checks the database, the schema version, the signing key and
  the policy document, and says which one is wrong.
- **Spend** — per-agent and per-tenant cost from the usage records, with aborted runs counted
  separately so a cheap run that failed is not mistaken for a cheap run that worked.
- **Refusals carry a `decision_id`** — including the ones raised by the wrong role, so "I pressed the
  button and nothing happened" has an answer.

## 0.1.0

First shape of the control plane: agents, versions, promotions, deployments, signed resolve, the
eight-check gate, the audit ledger and the freeze switch.
