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


def _rego_allow(tmp_path, policy: str, subject: dict, action: dict, env: str = "prod") -> bool:
    policy_path = tmp_path / "policy.rego"
    policy_path.write_text(policy, encoding="utf-8")
    input_path = tmp_path / "input.json"
    input_path.write_text(
        json.dumps({"subject": subject, "action": action, "context": {"env": env}}),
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
