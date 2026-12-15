# Security policy

`docket-server` is a package in the `docket` suite: contracts that are enforced at run time, not just
documented. A bypass is a security bug, not a feature request.

## Reporting a vulnerability

**Do not open a public issue.** Use GitHub's private reporting:

<https://github.com/ilkerhalil/agentic-framework/security/advisories/new>

Expect a first answer within seven days. If the report holds, the fix ships as a patch release and
the advisory is published after the fix — crediting you unless you ask otherwise. If it does not
hold, you get the reasoning, not silence.

## In scope

- the API's authorisation: a key acting outside its role or tenant, a signed resolve that
  returns more than the grant allows
- freeze bypass: any path that serves a frozen agent, including caches, the SDK's revocation
  cache, or the UI
- the audit chain: a record that can be dropped, reordered or edited without the Merkle check
  noticing
- webhook delivery: signature forgery, replay, or an SSRF through a subscriber URL
- the policy gate: a rule that evaluates to allow when it should refuse

## Out of scope

- findings that require a compromised host, a database superuser, or write access to the
  registry's own configuration
- dependency vulnerabilities already published upstream — report those to the upstream project;
  they arrive here through Dependabot
- the absence of a process sandbox: the runner enforces *what* an agent may do, not *where* it
  runs. Isolation is the container's job, and it is documented as a limit, not a hidden one

## What helps

A report lands faster with: the version (`pip show docket-server`), a minimal reproduction, and which of
the guarantees above you expected to hold. If you have a proof of concept, send it — do not sit on
it waiting for permission.
