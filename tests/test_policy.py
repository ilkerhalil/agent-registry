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


# -- yeni kurallar -----------------------------------------------------------


def test_policy_caps_latency(client, security_client):
    _policy(security_client, {"max_latency_p95_ms": 500})

    r = _stage(client)

    assert r.status_code == 409
    assert "p95 latency" in r.json()["message"]


def test_policy_enforces_an_allow_list(client, security_client):
    _policy(security_client, {"allow_tools": ["kb.search"]})

    r = _stage(client)

    assert r.status_code == 409
    assert "outside the allow-list" in r.json()["message"]


def test_policy_caps_data_scopes(client, security_client):
    _policy(security_client, {"max_data_scopes": 1})

    r = _stage(client)

    assert r.status_code == 409
    assert "data scopes exceed" in r.json()["message"]


def test_policy_requires_a_minimum_success_rate(client, security_client):
    _policy(security_client, {"min_success_rate": 0.99})

    r = _stage(client)

    assert r.status_code == 409
    assert "below policy minimum" in r.json()["message"]


def test_a_min_success_rate_without_eval_evidence_fails_closed(client, security_client):
    """Kanıt yoksa kural geçmiş sayılmaz: 'ölçülmedi' ile 'kötü' aynı kapıdan döner."""
    from agent_registry.manifest import AgentManifest
    from agent_registry.policy import evaluate

    problems = evaluate(
        {"min_success_rate": 0.9}, AgentManifest.model_validate(MANIFEST), None, None
    )
    assert problems == ["policy requires success_rate >= 0.9 but no eval result exists"]


def test_unknown_rule_names_are_refused_at_write_time(security_client):
    r = _policy(security_client, {"max_budget_usd_per_taskk": 1.0})

    assert r.status_code == 422
    assert r.json()["error"] == "invalid_policy"
    assert "unknown rule" in r.json()["detail"]["problems"][0]


def test_invalid_rule_values_are_refused(security_client):
    r = _policy(security_client, {"min_success_rate": 1.5})

    assert r.status_code == 422
    assert "min_success_rate must be <= 1" in r.json()["detail"]["problems"][0]


def test_promotion_records_the_policy_hash(client, security_client):
    _policy(security_client, {"deny_tools": ["nope"]})

    body = _stage(client).json()

    assert body["policy_hash"].startswith("sha256:")
    with pool().connection() as conn:
        row = conn.execute("SELECT policy_hash FROM promotion ORDER BY id DESC LIMIT 1").fetchone()
    assert row["policy_hash"] == body["policy_hash"]


def test_promotion_without_policies_records_no_hash(client):
    body = _stage(client).json()

    assert body["policy_hash"] is None


def test_the_new_rules_are_validated():
    from agent_registry.policy import validate_rules

    assert validate_rules({"approvals_on_content_change": "no"})
    assert validate_rules({"required_approver_roles": {"cloud_allowed": []}})
    assert validate_rules({"required_approver_roles": ["security"]})
    assert not validate_rules({"approvals_on_content_change": False})
    assert not validate_rules({"required_approver_roles": {"cloud_allowed": ["security"]}})


def test_manifest_changes_separates_authority_from_content():
    from agent_registry.manifest import AgentManifest
    from agent_registry.policy import manifest_changes

    base = AgentManifest.model_validate(MANIFEST)
    assert manifest_changes(base.model_dump(mode="json"), base) == []
    changed = AgentManifest.model_validate(dict(MANIFEST, purpose="farklı amaç"))
    assert manifest_changes(base.model_dump(mode="json"), changed) == []
    wider = AgentManifest.model_validate(dict(MANIFEST, tools=[*MANIFEST["tools"], "kb_search"]))
    assert manifest_changes(base.model_dump(mode="json"), wider) == ["tools"]


def test_cloud_allowed_none_and_false_are_the_same_change():
    from agent_registry.manifest import AgentManifest
    from agent_registry.policy import manifest_changes

    old = {k: v for k, v in MANIFEST.items() if k != "cloud_allowed"}
    new = AgentManifest.model_validate(dict(old, cloud_allowed=False))
    assert "cloud_allowed" not in manifest_changes(old, new)
    granted = AgentManifest.model_validate(dict(old, cloud_allowed=True))
    assert "cloud_allowed" in manifest_changes(old, granted)


def test_content_skip_needs_an_explicit_false_and_no_true():
    from agent_registry.policy import content_change_needs_approval

    assert content_change_needs_approval([]) is True
    assert content_change_needs_approval([{"rules": {}}]) is True
    assert (
        content_change_needs_approval([{"rules": {"approvals_on_content_change": False}}]) is False
    )
    assert (
        content_change_needs_approval(
            [
                {"rules": {"approvals_on_content_change": False}},
                {"rules": {"approvals_on_content_change": True}},
            ]
        )
        is True
    )


def test_required_roles_are_the_union_for_changed_fields():
    from agent_registry.policy import required_roles_for_change

    policies = [
        {"rules": {"required_approver_roles": {"cloud_allowed": ["security", "compliance"]}}},
        {"rules": {"required_approver_roles": {"data_scopes": ["security"]}}},
    ]
    assert required_roles_for_change(policies, ["cloud_allowed", "data_scopes"]) == [
        "compliance",
        "security",
    ]
    assert required_roles_for_change(policies, []) == []
