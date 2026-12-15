"""Araç → sunucu bağı kapıda: onaylı sunucu geçer, iptal edilmiş olan düşer.

Sunucu kaydı bir kimlik, iptali bir karar. Aracı iptal edilmiş sunucuda bırakmak, "kaydedildi
ama zorlanmıyor" demenin en sessiz hâli olurdu: kayıt doğru, çağrı yanlış.
"""

from __future__ import annotations

import copy

import pytest

from agent_registry.gate import load_catalogs, run_gate

CATALOGS = load_catalogs("catalogs")


def _manifest(**overrides):
    return {
        "agent": "claim-triage",
        "version": "2.3.1",
        "owner": "hasar-operasyon",
        "tenant": "denizbank",
        "purpose": "answer knowledge-base questions for the support desk",
        "model_policy": {
            "primary": "small-classifier",
            "escalate_to": "large-reasoner",
            "budget_usd_per_task": 0.004,
            "max_latency_p95_ms": 2500,
        },
        "tools": ["kb_search"],
        "data_scopes": ["kb:read"],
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
    """Gerçek `examples/kb-rag.eval.json` şekli: suites bir sözlük, `must_pass` anahtar adı."""
    return {
        "suite": "kb-rag-v1",
        "success_rate": 0.902,
        "total_cases": 180,
        "dataset_hash": "sha256:" + "9c4a6f2b" * 8,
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


def test_a_tool_on_an_approved_server_passes():
    check = _run()["tool_server"]

    assert check.passed, check.detail
    assert "1 of 1 tools on an approved server" in check.detail


def test_a_tool_on_a_revoked_server_fails_and_names_both():
    catalogs = copy.deepcopy(CATALOGS)
    for tool in catalogs["tools"]["tools"]:
        if tool["name"] == "kb_search":
            tool["server"] = "legacy-crm"

    check = _run(catalogs)["tool_server"]

    assert not check.passed
    assert "kb_search is served by legacy-crm, which is revoked" == check.detail


def test_a_tool_naming_an_unregistered_server_fails():
    catalogs = copy.deepcopy(CATALOGS)
    for tool in catalogs["tools"]["tools"]:
        if tool["name"] == "kb_search":
            tool["server"] = "nobody-registered-this"

    check = _run(catalogs)["tool_server"]

    assert not check.passed
    assert "kb_search names unregistered server nobody-registered-this" == check.detail


def test_a_tool_without_a_server_link_is_not_invented():
    """Sunucu bağı olmayan katalog eski katalogdur; kapı ona metadata uydurmaz."""
    catalogs = copy.deepcopy(CATALOGS)
    for tool in catalogs["tools"]["tools"]:
        tool.pop("server", None)

    check = _run(catalogs)["tool_server"]

    assert check.passed
    assert check.detail == "no tool names a server"


@pytest.mark.parametrize("server_status", ["approved", "revoked"])
def test_the_check_reads_the_registry_row_not_a_copy(server_status):
    """DB yolu da aynı kararı verir: `load_catalog_data` sunucuları katalogla birlikte getirir."""
    data = copy.deepcopy(CATALOGS)
    data["servers"] = {
        "servers": [
            {
                "name": "kb-mcp",
                "transport": "stdio",
                "endpoint": "uvx mcp-kb",
                "fingerprint": "fp-kb-1",
                "status": server_status,
            }
        ]
    }

    checks = run_gate(_manifest(), _evals(), data, conflicts=[])

    check = {c.name: c for c in checks}["tool_server"]
    assert check.passed is (server_status == "approved")
    if server_status == "revoked":
        assert "kb-mcp, which is revoked" in check.detail
