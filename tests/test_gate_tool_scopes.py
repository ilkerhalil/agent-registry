"""Kapı, araçların istediği kapsamları manifestle karşılaştırır.

Bir ajan `branch_assign` çağırıp manifestinde yalnız `branches:read` ilan ediyorsa, bu bir
nöbet hatası değil terfi hatasıdır: kapı bunu CI'da ve terfide söylemeli.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from agent_registry.gate import catalogs_dir, load_catalogs, run_gate

from .conftest import EVAL, MANIFEST

CATALOGS = load_catalogs(Path(__file__).resolve().parents[1] / "catalogs")


def _tool_scope_check(checks):
    return next(c for c in checks if c.name == "tool_scopes")


def test_a_manifest_whose_scopes_cover_its_tools_passes():
    check = _tool_scope_check(run_gate(MANIFEST, EVAL, CATALOGS))

    assert check.passed, check.detail
    assert "3 tools" in check.detail


def test_a_write_tool_without_the_write_scope_fails():
    """claim-triage `branch_assign` kullanıyor ama yalnız okuma ilan ediyor."""
    manifest = dict(MANIFEST, data_scopes=["claims:read", "branches:read"])

    check = _tool_scope_check(run_gate(manifest, EVAL, CATALOGS))

    assert not check.passed
    assert "branch_assign needs branches:write" in check.detail


def test_a_scope_from_another_tool_is_named_too():
    manifest = dict(MANIFEST, tools=["claim_read", "ticket_create"], data_scopes=["claims:read"])

    check = _tool_scope_check(run_gate(manifest, EVAL, CATALOGS))

    assert not check.passed
    assert "ticket_create needs tickets:write" in check.detail
    assert "claim_read" not in check.detail  # karşılanan araç gürültü yapmıyor


def test_a_tool_that_declares_no_scopes_fails_closed():
    """Bilinmeyen serbest değil: katalog susuyorsa kapı geçmez."""
    catalogs = {
        **CATALOGS,
        "tools": {
            "tools": [{"name": name} for name in ("policy_lookup", "claim_read", "branch_assign")]
        },
    }

    check = _tool_scope_check(run_gate(MANIFEST, EVAL, catalogs))

    assert not check.passed
    assert "no required_scopes" in check.detail
    assert "branch_assign" in check.detail


def test_a_tool_outside_the_catalog_is_left_to_the_tools_check():
    """İki kontrol aynı hatayı iki kez söylemesin: bilinmeyen araç `tools` kontrolünün işi."""
    manifest = dict(MANIFEST, tools=["claim_read", "ghost_tool"])

    checks = run_gate(manifest, EVAL, CATALOGS)

    assert not next(c for c in checks if c.name == "tools").passed
    assert _tool_scope_check(checks).passed


@pytest.mark.parametrize("kind", ["repo", "packaged"])
def test_every_catalog_tool_declares_its_scopes(kind):
    """Yeni bir araç eklenirken `required_scopes` unutulmasın: kapı onu geçirirdi."""
    if kind == "repo":
        catalogs = load_catalogs(Path(__file__).resolve().parents[1] / "catalogs")
    else:
        catalogs = load_catalogs(catalogs_dir())

    tools = catalogs["tools"]["tools"]
    assert tools
    for entry in tools:
        assert "required_scopes" in entry, entry["name"]
        assert isinstance(entry["required_scopes"], list)
