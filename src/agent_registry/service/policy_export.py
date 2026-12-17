"""Grant'ı dışarıya politika olarak vermek: Cedar ve Rego.

Registry bir gateway değil — isteği kesen bir vekil değil, manifesti onaylayan bir kapı. Bu yüzden
docket'in verdiği grant, ajanın kendi sürecinde yaşayan imzalı bir belge; zorlaması da çağıranın
dürüstlüğüne bağlı. Bu modül o boşluğu kapatır: manifestin söylediği yetkiyi **standart bir politika
diline** çevirir, böylece aynı karar OPA/Cedar destekleyen bir gateway'de (agentgateway, ToolHive,
Envoy ext_authz) de uygulanır.

Aynı manifest iki yerde aynı cevabı vermeli diye metin deterministik: sözlük sırası sabit, zaman
damgası yok, `policy_hash` metnin kendisinden türetiliyor ve CI'da çivilenebiliyor.
"""

from __future__ import annotations

import hashlib
import re

from .. import store
from .common import RegistryError

FORMATS = ("cedar", "rego")
# Hedef gateway. "docket": jenerik Cedar (ToolHive, AVP, Envoy ext_authz). "agentcore":
# Amazon Bedrock AgentCore Policy'nin beklediği varlık/eylem adları.
TARGETS = ("docket", "agentcore")

# Rego paket adları harf/rakam/altçizgi ister; ajan adı tire içerebilir.
_NON_IDENT = re.compile(r"[^a-zA-Z0-9_]")


def _ident(value: str) -> str:
    return _NON_IDENT.sub("_", value)


def _cedar_string(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _rego_string(value: str) -> str:
    return _cedar_string(value)


def _deny_all(fmt: str, reason: str, *, agent: str, version: str) -> str:
    """Yürürlükte olmayan sürüm için politika: hiçbir şeye izin yok, sebebi yorumda."""
    if fmt == "cedar":
        return (
            f"// docket: {agent}@{version} is not in force — {reason}\n"
            "// This policy intentionally permits nothing.\n"
            "forbid (principal, action, resource);\n"
        )
    return (
        f"package docket.{_ident(agent)}\n\n"
        f"# {agent}@{version} is not in force — {reason}\n"
        "default allow := false\n"
    )


def _cedar(
    agent: str, version: str, tenant: str, tools: list[str], scopes: list[str], env: str
) -> str:
    actions = ", ".join(f'Docket::Action::"{_cedar_string(tool)}"' for tool in tools) or "[]"
    scope_checks = " &&\n  ".join(
        f'context.scopes.contains("{_cedar_string(scope)}")' for scope in sorted(scopes)
    )
    conditions = [f'context.env == "{_cedar_string(env)}"', f'context.version == "{version}"']
    if scope_checks:
        conditions.append(scope_checks)
    body = " &&\n  ".join(conditions)
    return (
        f"// docket: {agent}@{version} — generated from the manifest, do not edit by hand.\n"
        "// Wire it into a Cedar-compatible gateway (ToolHive, AVP) as a policy set.\n"
        "permit (\n"
        f'  principal == Docket::Agent::"{_cedar_string(agent)}",\n'
        f"  action in [{actions}],\n"
        f'  resource == Docket::Tenant::"{_cedar_string(tenant)}"\n'
        ") when {\n"
        f"  {body}\n"
        "};\n"
    )


def _cedar_agentcore(
    agent: str, version: str, tools: list[str], gateway_arn: str, target_name: str
) -> str:
    """AgentCore Policy biçimi: eylem `<Target>___<tool>`, kaynak gateway ARN'i.

    Kimlik burada yazılmıyor: AgentCore gateway'i çağıranı JWT yetkilendiricisiyle doğrular,
    politika da yalnızca "hangi araç" sorusunu cevaplar. Bu yüzden `principal` serbest bırakılıyor
    ve kapsam koşulu konmuyor — kapsam terfi anında kapıda doğrulanmış bir olgudur, burada yeniden
    uydurulmaz.
    """
    actions = (
        ", ".join(
            f'AgentCore::Action::"{_cedar_string(target_name)}___{_cedar_string(tool)}"'
            for tool in sorted(tools)
        )
        or "[]"
    )
    return (
        f"// docket: {agent}@{version} — AgentCore Policy export, do not edit by hand.\n"
        "// Attach to a gateway policy engine with mode ENFORCE.\n"
        f"// Tools: {', '.join(sorted(tools)) or '(none)'}\n"
        "permit (\n"
        "  principal,\n"
        f"  action in [{actions}],\n"
        f'  resource == AgentCore::Gateway::"{_cedar_string(gateway_arn)}"\n'
        ");\n"
    )


def _rego(
    agent: str, version: str, tenant: str, tools: list[str], scopes: list[str], env: str
) -> str:
    tool_set = ", ".join(f'"{_rego_string(tool)}"' for tool in sorted(tools)) or None
    scope_set = ", ".join(f'"{_rego_string(scope)}"' for scope in sorted(scopes)) or None
    lines = [
        f"package docket.{_ident(agent)}",
        "",
        f"# {agent}@{version} — generated from the manifest, do not edit by hand.",
        "",
        "default allow := false",
        "",
        "allow if {",
        '\tinput.action.operation == "invoke_tool"',
        f'\tinput.subject.agent == "{_rego_string(agent)}"',
        f'\tinput.subject.version == "{version}"',
        f'\tinput.subject.tenant == "{_rego_string(tenant)}"',
        f'\tinput.context.env == "{_rego_string(env)}"',
    ]
    if tool_set:
        lines.append(f"\tinput.action.tool in {{{tool_set}}}")
    if scope_set:
        lines.append(f"\tevery scope in {{{scope_set}}} {{")
        lines.append("\t\tscope in input.subject.scopes")
        lines.append("\t}")
    lines.append("}")
    return "\n".join(lines) + "\n"


def policy_for(
    tenant: str,
    agent: str,
    version: str,
    *,
    env: str,
    fmt: str = "cedar",
    region: str | None = None,
    target: str = "docket",
    gateway_arn: str | None = None,
    target_name: str = "mcp",
) -> dict:
    if target not in TARGETS:
        raise RegistryError(
            f"unknown policy target {target!r}; expected one of {', '.join(TARGETS)}",
            status=422,
            code="unknown_policy_target",
        )
    if target == "agentcore" and fmt != "cedar":
        raise RegistryError(
            "AgentCore Policy speaks Cedar; ask for format=cedar",
            status=422,
            code="unsupported_policy_target",
        )
    if target == "agentcore" and not gateway_arn:
        raise RegistryError(
            "target=agentcore needs gateway_arn: the policy is scoped to one gateway",
            status=422,
            code="gateway_arn_required",
        )
    if fmt not in FORMATS:
        raise RegistryError(
            f"unknown policy format {fmt!r}; expected one of {', '.join(FORMATS)}",
            status=422,
            code="unknown_policy_format",
        )
    record = store.get_agent(tenant, agent)
    if record is None:
        raise RegistryError(f"agent {agent!r} is not registered", status=404, code="unknown_agent")
    row = store.get_version(record["id"], version)
    if row is None:
        raise RegistryError(
            f"version {version!r} of {agent} is not registered",
            status=404,
            code="unknown_version",
        )

    deployment = store.get_active_deployment(record["id"], env, region)
    in_force = row["state"] == "active" and deployment is not None
    manifest = row["manifest_json"] or {}

    if not in_force:
        reason = (
            f"version state is {row['state']!r}"
            if row["state"] != "active"
            else f"no active deployment in {env}"
        )
        text = _deny_all(fmt, reason, agent=agent, version=version)
    else:
        tenant_scope = manifest.get("tenant") or tenant
        tools = sorted(manifest.get("tools") or [])
        scopes = sorted(manifest.get("data_scopes") or [])
        if target == "agentcore":
            assert gateway_arn is not None  # yukarıda doğrulandı
            text = _cedar_agentcore(agent, version, tools, gateway_arn, target_name)
        else:
            builder = _cedar if fmt == "cedar" else _rego
            text = builder(agent, version, tenant_scope, tools, scopes, env)

    return {
        "format": fmt,
        "target": target,
        "agent": agent,
        "version": version,
        "tenant": tenant,
        "env": env,
        "in_force": in_force,
        "manifest_hash": row["manifest_hash"],
        "policy": text,
        "policy_hash": "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest(),
    }
