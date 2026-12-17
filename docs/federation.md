# Federation — importing servers without approving them

A registry that only knows what you typed into it is a registry that goes stale. `docket import-mcp`
reads the **official MCP Registry API** (`/v0/servers`, cursor-paged) or a `server.json` file and
writes the rows into `mcp_server`.

The rule that makes this safe is one line of policy: **an import is a record, an approval is a
decision.** Everything imported arrives as `pending`.

## Usage

```bash
# from an MCP Registry API
docket import-mcp --from-registry https://registry.modelcontextprotocol.io --tenant acme

# from a file: one server.json, an array, or {"servers": [...]}
docket import-mcp --from-file ./server.json --tenant acme --dry-run

# machine-readable
docket import-mcp --from-registry http://localhost:8080 --json
```

Output:

```
imported 2 new, 0 updated, 0 unchanged, 1 skipped
  skipped io.github.example/empty: no remote URL and no package to run
every imported server is pending: approve with PUT /v1/catalogs/servers/{name} before its tools can promote
```

## How a server is mapped

| in `server.json` | in `mcp_server` |
|---|---|
| `remotes[0].url` | `transport='http'`, `endpoint=<url>` |
| `packages[0].{registryType,identifier}` | `transport='stdio'`, `endpoint='<type>:<identifier>'` (e.g. `npm:@scope/pkg`) |
| neither | skipped, with the reason in the report |
| the whole document | `fingerprint = sha256:` of its canonical JSON |

`fingerprint` is what an approval is bound to: it is the exact text a human approved.

## What happens on the second run

- Same fingerprint, same endpoint → `unchanged`, nothing written.
- New fingerprint on a **pending** server → `updated`.
- New fingerprint on an **approved** server → the row is updated and the server stays `approved`, but
  it is listed under `approved_untouched` in the report: the approval now covers different content and
  a human should re-review it.
- **revoked stays revoked.** The upsert deliberately does not touch `status`; a sync must not resurrect
  a decision.

## Why pending, and not approved

Because the gate only accepts `approved`:

```
[FAIL] tool_server  kb_search is served by kb-mcp, which is pending approval
```

If import could approve, a compromised or merely noisy upstream registry would be a path to
production: point at it, sync, and every tool it lists becomes promotable. With `pending` the worst
case is a full catalogue page and a failing check that names the server.

## Limits

- **Metadata only.** The MCP Registry publishes discovery data; it does not publish tool schemas. An
  imported server gives you a name, a transport and an endpoint — not the tools it serves. Tool
  registration and schema observation still come from `POST /v1/catalogs/tools/{name}/observations`
  (`docket-runner mcp-lock --registry`).
- **No deletion.** Servers that disappear upstream are not removed here. Retirement is a decision, and
  decisions are not made by a diff.
- **No signature checking.** A `server.json` is data, not a signed artifact; the fingerprint proves
  "same text", not "trusted author". That is what the approval step is for.
- **Trust in the transport only.** `https://` upstreams are not pinned; a machine-in-the-middle can
  hand you a different catalogue. Run the import from a hardened CI runner, or vendor the file.
