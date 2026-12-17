# Policy export — the grant, in a language a gateway can run

docket is not a gateway. It does not sit on the request path; it decides whether a version may be
promoted and hands the agent a signed grant. That is the honest design, and it is also the honest
limit: enforcing the grant is the caller's job.

This page closes most of that gap without pretending to be a proxy. `docket` will render the
capability the manifest declares as a policy in **Cedar** or **Rego**, so the same decision can be
enforced by whatever already sits in front of the tool call: ToolHive's Cedar rules, agentgateway's
CEL/policy hooks, an Envoy `ext_authz` filter talking to OPA.

## The endpoint

```
GET /v1/agents/{tenant}/{name}/versions/{semver}/policy?format=cedar|rego&env=prod&region=default
```

```json
{
  "format": "cedar",
  "agent": "claim-triage",
  "version": "2.3.1",
  "tenant": "denizbank",
  "env": "prod",
  "in_force": true,
  "manifest_hash": "sha256:…",
  "policy": "// docket: claim-triage@2.3.1 …",
  "policy_hash": "sha256:…"
}
```

`policy_hash` is the SHA-256 of the policy text. Pin it in CI the way you pin the manifest hash: if
the manifest changes, the policy changes, and the pin moves with it.

## Cedar

```cedar
// docket: claim-triage@2.3.1 — generated from the manifest, do not edit by hand.
permit (
  principal == Docket::Agent::"claim-triage",
  action in [Docket::Action::"branch_assign", Docket::Action::"claim_read", Docket::Action::"policy_lookup"],
  resource == Docket::Tenant::"denizbank"
) when {
  context.env == "prod" &&
  context.version == "2.3.1" &&
  context.scopes.contains("branches:read") &&
  context.scopes.contains("branches:write") &&
  context.scopes.contains("claims:read")
};
```

The `context` contract the gateway has to fill:

| key | meaning |
|---|---|
| `context.env` | the deployment environment the call is made in |
| `context.version` | the agent version actually running (from the grant, not from a header) |
| `context.scopes` | the scopes the grant carries, as a set |

## Rego

```rego
package docket.claim_triage

default allow := false

allow if {
	input.action.operation == "invoke_tool"
	input.subject.agent == "claim-triage"
	input.subject.version == "2.3.1"
	input.subject.tenant == "denizbank"
	input.context.env == "prod"
	input.action.tool in {"branch_assign", "claim_read", "policy_lookup"}
	every scope in {"branches:read", "branches:write", "claims:read"} {
		scope in input.subject.scopes
	}
}
```

Input contract: `input.subject.{agent,version,tenant,scopes}`, `input.action.{operation,tool}`,
`input.context.env`.

## What "not in force" means

If the version is not `active`, or there is no active deployment in the requested `env`, the export
is a policy that permits **nothing**:

```cedar
// docket: claim-triage@2.3.1 is not in force — no active deployment in staging
forbid (principal, action, resource);
```

The alternative — exporting the manifest's permissions anyway — would let a stale pipeline copy keep
granting yesterday's access. A deny-all policy fails closed, and `in_force: false` says why.

## Is the text actually correct?

`tests/test_policy_semantics.py` runs both policies through their real evaluators — `opa eval` for
Rego, `cedar authorize` for Cedar — and asserts the decision, not the shape: the declared call is
allowed, an undeclared tool is refused, a missing scope is refused, and a wrong version, tenant or
`env` is refused. CI installs both binaries, so the exported text is executed on every push. Without
that test the generator could emit a policy that reads well and denies everything.

## Amazon Bedrock AgentCore Policy (`target=agentcore`)

```http
GET …/versions/2.3.1/policy?format=cedar&target=agentcore&gateway_arn=arn:aws:bedrock-agentcore:…
```

The same grant in the shape AgentCore Policy accepts: `AgentCore::Action::"<Target>___<tool>"` for each
declared tool, `resource == AgentCore::Gateway::"<arn>"` pinned to one gateway, `permit (principal, …)`
with **no** `when` clause. `principal` is deliberately unconstrained: the gateway's JWT authorizer owns
caller identity, and the scope condition was already checked at promotion — re-deriving it inside the
gateway would assert something nobody measured there.

**The trade this makes:** the export is *tool-level, not agent-level*. If one AgentCore gateway serves
several agents, any caller the gateway admits can use the tools listed in this policy, whatever agent
the grant was issued to. Keep a gateway to one agent, or add a `principal` clause yourself from your
authorizer's subject claim. `format=rego&target=agentcore` and a missing `gateway_arn` are both `422`
(`unsupported_policy_target`, `gateway_arn_required`).

## What this does not do

- It does not run the policy. docket has no evaluator; OPA and Cedar do.
- It does not know your resource hierarchy. `resource == Docket::Tenant::"…"` is the shape docket
  knows; a gateway with per-document resources has to map its own identifiers.
- It does not replace the grant. The signed grant is still what the agent presents; the exported
  policy is what a gateway can check without calling docket.
- It does not cover non-tool actions. A workflow that writes to a database through a non-MCP path is
  outside every check in this repository.
