"""Kapıda beceri: katalogda mı, istediği kapsam manifestin ilan ettiği kapsamların içinde mi?

Araçlar için iki kontrol var (`tools`, `tool_scopes`); beceri aynı deseni izler. Beceri bir araç
değildir ama bedava da değildir: kapsamı kendi söyler, kapı manifestten onu ilan etmesini ister.
"""

from __future__ import annotations

import copy

import pytest

from agent_registry.gate import load_catalogs, run_gate

CATALOGS = load_catalogs("catalogs")
HASH = "sha256:" + "9c4a6f2b" * 8


def _manifest(**overrides):
    return {
        "agent": "claim-triage",
        "version": "2.3.1",
        "owner": "hasar-operasyon",
        "tenant": "denizbank",
        "purpose": "route a claim to the expert queue that can close it",
        "model_policy": {
            "primary": "small-classifier",
            "escalate_to": "large-reasoner",
            "budget_usd_per_task": 0.004,
            "max_latency_p95_ms": 2500,
        },
        "tools": ["claim_read"],
        "skills": ["claim-brief"],
        "data_scopes": ["claims:read"],
        "evals": {
            "suite": "kb-rag-v1",
            "min_success_rate": 0.9,
            "must_pass": ["citation-grounding"],
        },
        "human_gate": "none",
        "sla": {"availability": 99.5, "fallback": "queue"},
        "retirement": "after the successor is green for 30 days",
        **overrides,
    }


def _evals():
    return {
        "suite": "kb-rag-v1",
        "success_rate": 0.95,
        "total_cases": 180,
        "dataset_hash": HASH,
        "harness_version": "docket-evalkit-0.1.1",
        "started_at": "2026-11-13T16:20:11+00:00",
        "finished_at": "2026-11-13T16:44:58+00:00",
        "suites": {
            "citation-grounding": {"passed": True, "success_rate": 0.95, "total_cases": 90},
            "adversarial": {"passed": True, "success_rate": 0.854, "total_cases": 90},
        },
        "min_success_rate": 0.9,
    }


def _run(catalogs=None, **manifest):
    checks = run_gate(
        _manifest(**manifest),
        _evals(),
        catalogs if catalogs is not None else CATALOGS,
        conflicts=[],
    )
    return {c.name: c for c in checks}


def test_a_declared_skill_on_the_catalog_passes():
    checks = _run()

    assert checks["skills"].passed, checks["skills"].detail
    assert checks["skill_scopes"].passed, checks["skill_scopes"].detail
    assert checks["skill_scopes"].detail == "1 skills within 1 declared scopes"


def test_a_skill_nobody_registered_fails_by_name():
    checks = _run(skills=["claim-brief", "hayalet-beceri"])

    assert not checks["skills"].passed
    assert checks["skills"].detail == "missing: ['hayalet-beceri']"


def test_a_skill_that_needs_a_scope_the_manifest_did_not_declare_fails():
    checks = _run(skills=["branch-router"])

    assert checks["skills"].passed
    assert not checks["skill_scopes"].passed
    assert checks["skill_scopes"].detail == (
        "not in data_scopes: branch-router needs branches:write"
    )


def test_declaring_the_scope_turns_the_same_skill_green():
    checks = _run(skills=["branch-router"], data_scopes=["claims:read", "branches:write"])

    assert checks["skill_scopes"].passed, checks["skill_scopes"].detail


def test_a_skill_entry_that_declares_no_scopes_is_not_free():
    catalogs = copy.deepcopy(CATALOGS)
    for entry in catalogs["skills"]["skills"]:
        if entry["name"] == "claim-brief":
            entry.pop("required_scopes")

    checks = _run(catalogs)

    assert not checks["skill_scopes"].passed
    assert (
        checks["skill_scopes"].detail == "catalog declares no required_scopes for: ['claim-brief']"
    )


def test_a_manifest_that_declares_no_skills_is_checked_all_the_same():
    """Eski manifestler `skills` alanını hiç yazmaz; kontrol yine de koşar ve geçer."""
    checks = _run(skills=[])

    assert checks["skills"].passed
    assert checks["skill_scopes"].passed
    assert checks["skill_scopes"].detail == "0 skills within 1 declared scopes"


def test_skills_survive_the_database_path_too():
    """`load_catalog_data` becerileri DB'den getirir; kapı aynı listeye bakar."""
    from agent_registry.service import catalogs as service_catalogs

    data = copy.deepcopy(CATALOGS)
    data["skills"] = {
        "skills": [
            {
                "name": "claim-brief",
                "owner": "hasar-operasyon",
                "description": "",
                "required_scopes": ["claims:read"],
            }
        ]
    }

    checks = run_gate(_manifest(), _evals(), data, conflicts=[])

    assert {c.name: c for c in checks}["skill_scopes"].passed
    assert service_catalogs.load_catalog_data("denizbank")["skills"]["skills"]


@pytest.mark.parametrize("declared", [[], ["claim-brief"]])
def test_the_check_count_does_not_depend_on_the_manifest(declared):
    checks = run_gate(_manifest(skills=declared), _evals(), CATALOGS, conflicts=[])

    assert [c.name for c in checks][-5:] == [
        "skills",
        "skill_scopes",
        "models",
        "callers",
        "scope_conflict",
    ]
    assert len(checks) == 13
