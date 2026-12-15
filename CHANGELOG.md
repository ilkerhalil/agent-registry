# Changelog

`docket-server` ships to PyPI as well as Docker; it needs a database and a signing key, so the image
and the repository remain the normal way to run it. Versions here track the API contract the SDKs are
pinned to.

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
