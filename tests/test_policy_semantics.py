"""İhraç edilen politika *çalıştırılabilir* mi — şekli doğru olmak yetmez.

`test_policy_export.py` metnin içinde `permit (` ve `every scope in` arıyor; bu, politikanın
istediğim kararı verdiğini göstermez. Burada iki gerçek değerlendirici var: `opa` (Rego) ve
`cedar` (Cedar CLI). İkisi de yoksa testler atlanır — ama CI'da ikisi de kurulu, yani yayımlanan
metin her push'ta gerçekten çalıştırılıyor.

Neden önemli: bir kapsam adını yanlış yazsam, ya da `every` yerine `some` bıraksam, metin testleri
yeşil kalır ve gateway her çağrıyı reddeder (ya da hepsini kabul eder).
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from .conftest import EVAL, MANIFEST

BASE = "/v1/agents/denizbank/claim-triage"

OPA = shutil.which("opa") or "/tmp/opa"
CEDAR = shutil.which("cedar")

requires_opa = pytest.mark.skipif(
    not Path(OPA).exists(), reason="opa binary is not installed (see .github/workflows/ci.yml)"
)
requires_cedar = pytest.mark.skipif(CEDAR is None, reason="cedar CLI is not installed")


def _in_force(client):
    assert (
        client.post(
            "/v1/agents",
            json={
                "name": "claim-triage",
                "tenant": "denizbank",
                "owner_team": "hasar-operasyon",
                "purpose": "Hasar ihbarını branşa ve uzmanlığa yönlendirir",
            },
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"{BASE}/versions", json={"manifest": dict(MANIFEST, version="2.3.1")}
        ).status_code
        == 201
    )
    assert client.post(f"{BASE}/versions/2.3.1:validate", json=EVAL).status_code == 200
    assert client.post(f"{BASE}/versions/2.3.1:promote", json={"env": "prod"}).status_code == 200


def _rego_allow(
    tmp_path,
    policy: str,
    subject: dict,
    action: dict,
    env: str = "prod",
    context: dict | None = None,
) -> bool:
    policy_path = tmp_path / "policy.rego"
    policy_path.write_text(policy, encoding="utf-8")
    input_path = tmp_path / "input.json"
    input_path.write_text(
        json.dumps(
            {"subject": subject, "action": action, "context": {"env": env, **(context or {})}}
        ),
        encoding="utf-8",
    )
    result = subprocess.run(
        [
            OPA,
            "eval",
            "-f",
            "json",
            "-d",
            str(policy_path),
            "-i",
            str(input_path),
            "data.docket.claim_triage.allow",
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    expressions = payload["result"][0]["expressions"]
    return bool(expressions[0]["value"])


def _cedar_decision(tmp_path, policy: str, principal: str, action: str, context: dict) -> bool:
    assert CEDAR is not None, "cedar CLI is not installed"
    policy_path = tmp_path / "policy.cedar"
    policy_path.write_text(policy, encoding="utf-8")
    entities = tmp_path / "entities.json"
    entities.write_text("[]", encoding="utf-8")
    # cedar 4.x context'i dosyadan okur; DENY kararı çıkış kodu 2'dir ve bu bir hata değildir.
    context_path = tmp_path / "context.json"
    context_path.write_text(json.dumps(context), encoding="utf-8")
    result = subprocess.run(
        [
            CEDAR,
            "authorize",
            "--policies",
            str(policy_path),
            "--entities",
            str(entities),
            "--principal",
            principal,
            "--action",
            action,
            "--resource",
            'Docket::Tenant::"denizbank"',
            "--context",
            str(context_path),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode in (0, 2), result.stdout + result.stderr
    return "ALLOW" in result.stdout.upper()


def _subject(**overrides) -> dict:
    subject = {
        "agent": "claim-triage",
        "version": "2.3.1",
        "tenant": "denizbank",
        "scopes": list(MANIFEST["data_scopes"]),
    }
    subject.update(overrides)
    return subject


# --- Rego -------------------------------------------------------------------------------


@requires_opa
def test_the_exported_rego_allows_exactly_the_declared_call(client, tmp_path):
    _in_force(client)
    policy = client.get(f"{BASE}/versions/2.3.1/policy?format=rego").json()["policy"]

    tool = MANIFEST["tools"][0]
    allowed = _rego_allow(tmp_path, policy, _subject(), {"operation": "invoke_tool", "tool": tool})

    assert allowed is True


@requires_opa
@pytest.mark.parametrize(
    "case",
    [
        ("a tool that is not declared", {"operation": "invoke_tool", "tool": "delete_everything"}),
        ("a read, not a tool call", {"operation": "read_catalog"}),
    ],
)
def test_the_exported_rego_refuses_what_the_manifest_never_granted(client, tmp_path, case):
    _in_force(client)
    policy = client.get(f"{BASE}/versions/2.3.1/policy?format=rego").json()["policy"]
    label, action = case

    assert _rego_allow(tmp_path, policy, _subject(), action) is False, label


@requires_opa
def test_a_missing_scope_is_refused_even_with_every_other_field_right(client, tmp_path):
    _in_force(client)
    policy = client.get(f"{BASE}/versions/2.3.1/policy?format=rego").json()["policy"]
    short = list(MANIFEST["data_scopes"])[:-1]

    assert (
        _rego_allow(
            tmp_path,
            policy,
            _subject(scopes=short),
            {"operation": "invoke_tool", "tool": MANIFEST["tools"][0]},
        )
        is False
    )


@requires_opa
@pytest.mark.parametrize(
    "case",
    [
        ("another version", _subject(version="9.9.9"), "prod"),
        ("another tenant", _subject(tenant="baska-banka"), "prod"),
        ("staging", _subject(), "staging"),
    ],
)
def test_the_exported_rego_binds_to_version_tenant_and_env(client, tmp_path, case):
    _in_force(client)
    policy = client.get(f"{BASE}/versions/2.3.1/policy?format=rego").json()["policy"]
    label, subject, env = case

    action = {"operation": "invoke_tool", "tool": MANIFEST["tools"][0]}
    assert _rego_allow(tmp_path, policy, subject, action, env=env) is False, label


@requires_opa
def test_a_version_out_of_force_exports_rego_that_allows_nothing(client, tmp_path):
    assert (
        client.post(
            "/v1/agents",
            json={
                "name": "claim-triage",
                "tenant": "denizbank",
                "owner_team": "hasar-operasyon",
                "purpose": "Hasar ihbarını branşa ve uzmanlığa yönlendirir",
            },
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"{BASE}/versions", json={"manifest": dict(MANIFEST, version="4.0.0")}
        ).status_code
        == 201
    )
    policy = client.get(f"{BASE}/versions/4.0.0/policy?format=rego").json()["policy"]

    action = {"operation": "invoke_tool", "tool": MANIFEST["tools"][0]}
    assert _rego_allow(tmp_path, policy, _subject(version="4.0.0"), action) is False


# --- Cedar ------------------------------------------------------------------------------


def _cedar_context(scopes: list[str], version: str = "2.3.1", env: str = "prod") -> dict:
    return {"env": env, "version": version, "scopes": scopes}


@requires_cedar
def test_the_exported_cedar_allows_the_declared_call(client, tmp_path):
    _in_force(client)
    policy = client.get(f"{BASE}/versions/2.3.1/policy?format=cedar").json()["policy"]

    allowed = _cedar_decision(
        tmp_path,
        policy,
        'Docket::Agent::"claim-triage"',
        f'Docket::Action::"{MANIFEST["tools"][0]}"',
        _cedar_context(list(MANIFEST["data_scopes"])),
    )

    assert allowed is True


@requires_cedar
@pytest.mark.parametrize(
    "case",
    [
        (
            "a tool that is not declared",
            'Docket::Action::"delete_everything"',
            None,
            "prod",
        ),
        ("a missing scope", None, None, "prod"),
        ("another version", None, "9.9.9", "prod"),
        ("staging", None, None, "staging"),
    ],
)
def test_the_exported_cedar_refuses_everything_else(client, tmp_path, case):
    label, action, version, env = case
    _in_force(client)
    policy = client.get(f"{BASE}/versions/2.3.1/policy?format=cedar").json()["policy"]
    scopes = list(MANIFEST["data_scopes"])
    if label == "a missing scope":
        scopes = scopes[:-1]

    decision = _cedar_decision(
        tmp_path,
        policy,
        'Docket::Agent::"claim-triage"',
        action or f'Docket::Action::"{MANIFEST["tools"][0]}"',
        _cedar_context(scopes, version=version or "2.3.1", env=env),
    )
    assert decision is False, label


# --- AgentCore hedefi --------------------------------------------------------------------

GATEWAY_ARN = "arn:aws:bedrock-agentcore:eu-central-1:123456789012:gateway/claims"
GATEWAY = f'AgentCore::Gateway::"{GATEWAY_ARN}"'


def _agentcore_decision(tmp_path, policy: str, action: str, resource: str = GATEWAY) -> bool:
    assert CEDAR is not None
    policy_path = tmp_path / "agentcore.cedar"
    policy_path.write_text(policy, encoding="utf-8")
    entities = tmp_path / "entities.json"
    entities.write_text("[]", encoding="utf-8")
    context_path = tmp_path / "context.json"
    context_path.write_text("{}", encoding="utf-8")
    # AgentCore `principal`u serbest bırakır: çağıranı gateway'in JWT yetkilendiricisi doğrular.
    result = subprocess.run(
        [
            CEDAR,
            "authorize",
            "--policies",
            str(policy_path),
            "--entities",
            str(entities),
            "--principal",
            'Docket::Agent::"claim-triage"',
            "--action",
            action,
            "--resource",
            resource,
            "--context",
            str(context_path),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode in (0, 2), result.stdout + result.stderr
    return "ALLOW" in result.stdout.upper()


@requires_cedar
def test_the_agentcore_export_permits_the_declared_tools_only(client, tmp_path):
    _in_force(client)
    policy = client.get(
        f"{BASE}/versions/2.3.1/policy?format=cedar&target=agentcore&gateway_arn={GATEWAY_ARN}"
    ).json()["policy"]

    tool = MANIFEST["tools"][0]
    allowed = _agentcore_decision(tmp_path, policy, f'AgentCore::Action::"mcp___{tool}"')
    refused = _agentcore_decision(tmp_path, policy, 'AgentCore::Action::"mcp___delete_everything"')

    assert "AgentCore::Gateway" in policy
    assert allowed is True
    assert refused is False


@requires_cedar
def test_the_agentcore_export_is_scoped_to_one_gateway(client, tmp_path):
    _in_force(client)
    policy = client.get(
        f"{BASE}/versions/2.3.1/policy?format=cedar&target=agentcore&gateway_arn={GATEWAY_ARN}"
    ).json()["policy"]

    other = _agentcore_decision(
        tmp_path,
        policy,
        f'AgentCore::Action::"mcp___{MANIFEST["tools"][0]}"',
        resource=f'AgentCore::Gateway::"{GATEWAY_ARN.replace("/claims", "/other")}"',
    )

    assert other is False


def test_agentcore_without_a_gateway_arn_is_a_422(client):
    response = client.get(f"{BASE}/versions/2.3.1/policy?format=cedar&target=agentcore")

    assert response.status_code == 422
    assert response.json()["error"] == "gateway_arn_required"


def test_rego_has_no_agentcore_form(client):
    response = client.get(
        f"{BASE}/versions/2.3.1/policy?format=rego&target=agentcore&gateway_arn=x"
    )

    assert response.status_code == 422
    assert response.json()["error"] == "unsupported_policy_target"


# --- yedi kural: 2, 3, 4, 5, 7 ------------------------------------------------------------
#
# Kural 1 manifestin araç listesidir (yukarıdaki testler). Kural 6 acil durdurmadır, politikaya
# girmez — `:freeze` + SDK. Buradaki beş kural ihraç edilen metnin içinde koşar: "onay gerekli"
# gateway'de tek yolla ifade edilir, çağrılan araç `context.approval_ids` içinde değilse ret.
# Kararı geçit alır; politika yalnız onaysız çağrıyı kapatır.

WRITE_CALL = {"operation": "invoke_tool", "tool": "branch_assign"}
READ_CALL = {"operation": "invoke_tool", "tool": "policy_lookup"}


def _in_force_variant(client, *, env: str = "prod", criticality: str = "standard", **extra):
    assert (
        client.post(
            "/v1/agents",
            json={
                "name": "claim-triage",
                "tenant": "denizbank",
                "owner_team": "hasar-operasyon",
                "purpose": "Hasar ihbarını branşa ve uzmanlığa yönlendirir",
                "criticality": criticality,
            },
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"{BASE}/versions", json={"manifest": dict(MANIFEST, version="2.3.1", **extra)}
        ).status_code
        == 201
    )
    assert client.post(f"{BASE}/versions/2.3.1:validate", json=EVAL).status_code == 200
    assert client.post(f"{BASE}/versions/2.3.1:promote", json={"env": "prod"}).status_code == 200
    if env != "prod":
        # prod dışı ortamın deployment'ı ancak sürüm aktifken oluşur; önce prod'a terfi gerekir.
        assert client.post(f"{BASE}/versions/2.3.1:promote", json={"env": env}).status_code == 200


def _rego_policy(client, env: str = "prod", version: str = "2.3.1") -> str:
    return client.get(f"{BASE}/versions/{version}/policy?format=rego&env={env}").json()["policy"]


def _cedar_policy(client, env: str = "prod", version: str = "2.3.1") -> str:
    return client.get(f"{BASE}/versions/{version}/policy?format=cedar&env={env}").json()["policy"]


@requires_opa
def test_rule_2_a_level2_write_needs_approval(client, tmp_path):
    _in_force_variant(client, criticality="level2")
    policy = _rego_policy(client)

    assert _rego_allow(tmp_path, policy, _subject(), WRITE_CALL) is False
    assert (
        _rego_allow(
            tmp_path, policy, _subject(), WRITE_CALL, context={"approval_ids": ["branch_assign"]}
        )
        is True
    )
    # Okuma onay istemez; kural 2 yalnız yazmaya bakar.
    assert _rego_allow(tmp_path, policy, _subject(), READ_CALL) is True


@requires_cedar
def test_rule_2_a_level2_write_needs_approval_cedar(client, tmp_path):
    _in_force_variant(client, criticality="level2")
    policy = _cedar_policy(client)
    scopes = list(MANIFEST["data_scopes"])
    write = 'Docket::Action::"branch_assign"'
    read = 'Docket::Action::"policy_lookup"'

    assert (
        _cedar_decision(
            tmp_path, policy, 'Docket::Agent::"claim-triage"', write, _cedar_context(scopes)
        )
        is False
    )
    assert (
        _cedar_decision(
            tmp_path,
            policy,
            'Docket::Agent::"claim-triage"',
            write,
            _cedar_context(scopes) | {"approval_ids": ["branch_assign"]},
        )
        is True
    )
    assert (
        _cedar_decision(
            tmp_path, policy, 'Docket::Agent::"claim-triage"', read, _cedar_context(scopes)
        )
        is True
    )


@requires_opa
def test_rule_3_a_tainted_run_needs_approval_for_writes(client, tmp_path):
    _in_force_variant(client)
    policy = _rego_policy(client)

    tainted = {"tainted": True}
    assert _rego_allow(tmp_path, policy, _subject(), WRITE_CALL, context=tainted) is False
    assert (
        _rego_allow(
            tmp_path,
            policy,
            _subject(),
            WRITE_CALL,
            context=tainted | {"approval_ids": ["branch_assign"]},
        )
        is True
    )
    assert _rego_allow(tmp_path, policy, _subject(), WRITE_CALL, context={"tainted": False}) is True
    # Okuma kirlenmiş çalışmada da serbest (kural 3 yazma / dışa gönderim içindir).
    assert _rego_allow(tmp_path, policy, _subject(), READ_CALL, context=tainted) is True


@requires_cedar
def test_rule_3_a_tainted_run_needs_approval_for_writes_cedar(client, tmp_path):
    _in_force_variant(client)
    policy = _cedar_policy(client)
    scopes = list(MANIFEST["data_scopes"])
    base = _cedar_context(scopes)
    write = 'Docket::Action::"branch_assign"'

    assert (
        _cedar_decision(
            tmp_path, policy, 'Docket::Agent::"claim-triage"', write, base | {"tainted": True}
        )
        is False
    )
    assert (
        _cedar_decision(
            tmp_path,
            policy,
            'Docket::Agent::"claim-triage"',
            write,
            base | {"tainted": True, "approval_ids": ["branch_assign"]},
        )
        is True
    )
    assert _cedar_decision(tmp_path, policy, 'Docket::Agent::"claim-triage"', write, base) is True


@requires_opa
def test_rule_4_a_large_batch_needs_approval(client, tmp_path):
    _in_force_variant(client)
    policy = _rego_policy(client)

    assert (
        _rego_allow(tmp_path, policy, _subject(), READ_CALL, context={"batch_records": 1500})
        is False
    )
    assert (
        _rego_allow(
            tmp_path,
            policy,
            _subject(),
            READ_CALL,
            context={"batch_records": 1500, "approval_ids": ["policy_lookup"]},
        )
        is True
    )
    assert (
        _rego_allow(tmp_path, policy, _subject(), READ_CALL, context={"batch_records": 500}) is True
    )


@requires_opa
def test_rule_4_the_threshold_is_part_of_the_export(client, tmp_path):
    _in_force_variant(client)
    policy = client.get(f"{BASE}/versions/2.3.1/policy?format=rego&batch_limit=2000").json()[
        "policy"
    ]

    assert (
        _rego_allow(tmp_path, policy, _subject(), READ_CALL, context={"batch_records": 1500})
        is True
    )
    assert (
        _rego_allow(tmp_path, policy, _subject(), READ_CALL, context={"batch_records": 2500})
        is False
    )


@requires_cedar
def test_rule_4_a_large_batch_needs_approval_cedar(client, tmp_path):
    _in_force_variant(client)
    policy = _cedar_policy(client)
    base = _cedar_context(list(MANIFEST["data_scopes"]))
    call = 'Docket::Action::"policy_lookup"'

    assert (
        _cedar_decision(
            tmp_path, policy, 'Docket::Agent::"claim-triage"', call, base | {"batch_records": 1500}
        )
        is False
    )
    assert (
        _cedar_decision(
            tmp_path,
            policy,
            'Docket::Agent::"claim-triage"',
            call,
            base | {"batch_records": 1500, "approval_ids": ["policy_lookup"]},
        )
        is True
    )
    assert (
        _cedar_decision(
            tmp_path, policy, 'Docket::Agent::"claim-triage"', call, base | {"batch_records": 500}
        )
        is True
    )


@requires_opa
def test_rule_5_sandbox_policy_excludes_production_tools(client, tmp_path):
    _in_force_variant(client, env="sandbox")
    policy = _rego_policy(client, env="sandbox")

    # policy_lookup production:false → sandbox'ta serbest; branch_assign production:true → yok.
    assert _rego_allow(tmp_path, policy, _subject(), READ_CALL, env="sandbox") is True
    assert _rego_allow(tmp_path, policy, _subject(), WRITE_CALL, env="sandbox") is False


@requires_opa
def test_rule_5_a_sandbox_with_no_safe_tool_permits_nothing(client, tmp_path):
    _in_force_variant(client, env="sandbox", tools=["branch_assign", "claim_read"])
    body = client.get(f"{BASE}/versions/2.3.1/policy?format=rego&env=sandbox").json()

    assert "default allow := false" in body["policy"]
    assert "invoke_tool" not in body["policy"]
    assert _rego_allow(tmp_path, body["policy"], _subject(), WRITE_CALL, env="sandbox") is False


@requires_opa
def test_rule_7_pilot_group_is_required_when_declared(client, tmp_path):
    _in_force_variant(client, pilot_groups=["pilot-a", "pilot-b"])
    policy = _rego_policy(client)

    assert (
        _rego_allow(tmp_path, policy, _subject(), READ_CALL, context={"pilot_group": "pilot-a"})
        is True
    )
    assert (
        _rego_allow(tmp_path, policy, _subject(), READ_CALL, context={"pilot_group": "baska"})
        is False
    )
    assert _rego_allow(tmp_path, policy, _subject(), READ_CALL) is False


@requires_cedar
def test_rule_7_pilot_group_is_required_cedar(client, tmp_path):
    _in_force_variant(client, pilot_groups=["pilot-a"])
    policy = _cedar_policy(client)
    base = _cedar_context(list(MANIFEST["data_scopes"]))
    call = 'Docket::Action::"policy_lookup"'

    assert (
        _cedar_decision(
            tmp_path,
            policy,
            'Docket::Agent::"claim-triage"',
            call,
            base | {"pilot_group": "pilot-a"},
        )
        is True
    )
    assert (
        _cedar_decision(
            tmp_path, policy, 'Docket::Agent::"claim-triage"', call, base | {"pilot_group": "baska"}
        )
        is False
    )
    assert _cedar_decision(tmp_path, policy, 'Docket::Agent::"claim-triage"', call, base) is False


def test_without_pilot_groups_the_policy_does_not_mention_the_context_key(client):
    _in_force_variant(client)

    assert "pilot_group" not in _rego_policy(client)
    assert "pilot_group" not in _cedar_policy(client)
