# Changelog

`docket-server` is not on PyPI: it needs a database and a signing key, so it ships as an image and a
repo. Versions here track the API contract the SDKs are pinned to.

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
