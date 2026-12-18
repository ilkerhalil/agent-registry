# Publishing docket to PyPI

Four distributions, one order. All four are on the index: `docket-sdk` at `0.2.0`, `docket-runner` at `0.1.3`,
`docket-evalkit` at `0.1.1`, and `docket-server` at `0.10.1`.

The server was the last one out, and not by choice. Its wheel carried no `sql/` and no `catalogs/`,
so `docket init-db` failed for anyone who installed instead of cloning; `force-include` puts both
inside `agent_registry` and the code prefers the repo layout when it is there. The image is still the
recommended deployment — a wheel cannot carry a database or a signing key — but the wheel is now a
working install path, not a stub.

| Distribution | Repository | Import | CLI | Version |
|---|---|---|---|---|
| `docket-sdk` | `agent-registry-sdk` | `docket` | — | 0.2.0 |
| `docket-runner` | `agent-runner` | `docket_runner` | `docket-runner` | 0.1.3 |
| `docket-evalkit` | `evalkit` | `docket_evalkit` | `docket-evalkit` | 0.1.1 |
| `docket-server` | `agent-registry` | `agent_registry` | `docket` | 0.10.1 |

The repositories keep their original names; only the distributions are `docket-*`. PyPI normalises
`-` and `_`, so `docket-sdk` and `docket_sdk` are the same project.

## Order matters

`docket-runner` and `docket-evalkit` both declare `docket-sdk>=0.1.0,<0.2`. Publishing them before
the SDK means their installs cannot resolve. Publish the SDK first, confirm it is on the index, then
the other two, then (optionally) the server.

## Authorisation: trusted publisher, not a token

`publish.yml` in each repository uploads with OIDC (`id-token: write`, `environment: pypi`) and keeps
no secret. PyPI has to know in advance that this repository may publish this name — that is a
*pending publisher* for a project that does not exist yet.

For each of the three libraries, at <https://pypi.org/manage/account/publishing/> → *Add a new pending
publisher*:

- Project name: the distribution (`docket-sdk`)
- Owner: `ilkerhalil`
- Repository name: the **GitHub** repository (`agent-registry-sdk`) — not the distribution name
- Workflow name: `publish.yml`
- Environment name: `pypi`

Shipped: `docket-sdk` at `0.2.0`, `docket-runner` at `0.1.3`, `docket-evalkit` at `0.1.1`, `docket-server` at
`0.10.1` — all published by tag from their repositories. The pending publishers converted into normal
trusted publishers on first use, so the next release needs **no PyPI form at all** — bump `version`
in `pyproject.toml`, commit, push, then tag the same commit:

```bash
git tag v0.10.1 && git push origin v0.10.1
```

The tag is the release; `publish.yml` builds the wheel, uploads it with OIDC, and refuses a version
that is already on the index (`Refuse to overwrite an already published version`). A wheel cannot be
deleted from PyPI afterwards, so a bad release is fixed forward: 0.5.0 shipped a server route that
could not address a namespaced MCP name, and 0.5.1 carried the fix.

### If you would rather use an API token

An account-scoped token works too, and is the only token kind that can create a **new** project name:
project-scoped tokens only cover projects that already exist. Put it in `~/.config/pypi/token`
(mode `600`, never in the repository) and:

```bash
uv build --no-sources
UV_PUBLISH_TOKEN=$(cat ~/.config/pypi/token) uv publish
```

## Verifying the upload

```bash
# the index knows the version
curl -s https://pypi.org/pypi/docket-sdk/json | jq -r '.info.version'

# a clean environment can install it
uv venv /tmp/pubcheck && uv pip install --python /tmp/pubcheck/bin/python docket-sdk
/tmp/pubcheck/bin/python -c "import docket; print(docket.__name__)"

# the CLI entry points exist
uv pip install --python /tmp/pubcheck/bin/python docket-runner docket-evalkit
/tmp/pubcheck/bin/docket-runner --help
/tmp/pubcheck/bin/docket-evalkit --help
```

## Failure modes, and what they mean

| Error | Cause | Fix |
|---|---|---|
| `invalid-publisher` / `Trusted publishing exchange failure` | no pending publisher, or a field does not match (owner, repository, workflow, environment) | fix the PyPI form; the distribution and repository names are easy to swap |
| `400 File already exists` | that version is already on the index | bump `version` in `pyproject.toml`; a version is never reusable, even after a yank |
| `403 Invalid or non-existent authentication information` | token missing, expired, or project-scoped against a new name | use an account-scoped token, or switch to OIDC |
| install cannot resolve `docket-sdk` | the SDK was not published first | publish the SDK, then retry |

The preflight step in `publish.yml` refuses an already-published version *before* the upload, and it
prints the current owner, so a name collision shows up as a readable error instead of a silent
failure.
