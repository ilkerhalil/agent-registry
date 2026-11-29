"""Policy-as-code: aktif kurallar terfi kapısına katılır."""

from __future__ import annotations

from agent_registry import service
from agent_registry.db import pool

from .conftest import EVAL, MANIFEST

BASE = "/v1/agents/denizbank/claim-triage"


def _agent(client, criticality="standard"):
    return client.post(
        "/v1/agents",
        json={
            "name": "claim-triage",
            "tenant": "denizbank",
            "owner_team": "hasar-operasyon",
            "purpose": "Hasar ihbarını branşa ve uzmanlığa yönlendirir",
            "criticality": criticality,
        },
    )


def _stage(client, *, criticality="standard", manifest=None):
    _agent(client, criticality)
    client.post(f"{BASE}/versions", json={"manifest": manifest or MANIFEST})
    client.post(f"{BASE}/versions/2.3.1:validate", json=EVAL)
    return client.post(f"{BASE}/versions/2.3.1:promote", json={"env": "prod"})


def _policy(security_client, rules, name="guardrails", tenant=None):
    url = f"/v1/policies/{name}" + (f"?tenant={tenant}" if tenant else "")
    return security_client.put(url, json={"rules": rules})


def test_policy_requires_human_gate_for_critical_agents(client, security_client):
    assert (
        _policy(security_client, {"require_human_gate_for_criticality": ["high"]}).status_code
        == 200
    )

    r = _stage(client, criticality="high", manifest=dict(MANIFEST, human_gate=None))

    assert r.status_code == 409
    assert "policy" in r.json()["message"]
    assert "human_gate" in r.json()["message"]


def test_policy_denies_tool(client, security_client):
    _policy(security_client, {"deny_tools": ["claim_read"]})

    r = _stage(client)

    assert r.status_code == 409
    assert "denied tools" in r.json()["message"]


def test_policy_limits_budget(client, security_client):
    _policy(security_client, {"max_budget_usd_per_task": 0.001})

    r = _stage(client)

    assert r.status_code == 409
    assert "budget" in r.json()["message"]


def test_policy_that_passes_is_recorded_with_its_hash(client, security_client):
    _policy(security_client, {"deny_tools": ["nope"]})

    assert _stage(client).status_code == 200

    with pool().connection() as conn:
        row = conn.execute(
            "SELECT gate_results_json FROM promotion ORDER BY id DESC LIMIT 1"
        ).fetchone()
    checks = row["gate_results_json"]["checks"]
    policy = next(check for check in checks if check["name"] == "policy")
    assert policy["passed"] is True
    assert "sha256:" in policy["detail"]


def test_policy_denies_a_model(client, security_client):
    _policy(security_client, {"deny_models": ["large-reasoner"]})

    r = _stage(client)

    assert r.status_code == 409
    assert "denied models" in r.json()["message"]


def test_policy_can_raise_the_required_approvals(client, security_client):
    _policy(security_client, {"required_approvals_for_criticality": {"high": 2}})
    _agent(client, criticality="high")
    client.post(f"{BASE}/versions", json={"manifest": MANIFEST})
    client.post(f"{BASE}/versions/2.3.1:validate", json=EVAL)

    pending = service.promote_version(
        tenant="denizbank", name="claim-triage", semver="2.3.1", actor="first", env="prod"
    )
    approved = service.approve_promotion(promotion_id=pending["promotion_id"], actor="second")

    assert pending["state"] == "pending"
    assert approved["state"] == "active"


def test_policy_is_tenant_scoped(client, security_client):
    _policy(security_client, {"deny_tools": ["claim_read"]}, tenant="other")

    assert _stage(client).status_code == 200


def test_list_policies(security_client):
    _policy(security_client, {"deny_tools": ["x"]})

    r = security_client.get("/v1/policies")

    assert r.status_code == 200
    assert [p["name"] for p in r.json()["policies"]] == ["guardrails"]


def test_publisher_cannot_write_policy(client):
    r = client.put("/v1/policies/guardrails", json={"rules": {"deny_tools": ["x"]}})

    assert r.status_code == 403
