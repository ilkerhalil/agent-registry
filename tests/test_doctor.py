"""`docket doctor`: kurulum çalışmadan önce sorunları söyler."""

from __future__ import annotations

from agent_registry import cli
from agent_registry.config import get_settings
from agent_registry.doctor import run_doctor


def _by_name(findings):
    return {finding.name: finding for finding in findings}


def test_doctor_is_green_on_a_healthy_install(monkeypatch):
    monkeypatch.setenv("REGISTRY_SIGNING_KEY", "doctor-key-with-enough-entropy")
    get_settings.cache_clear()
    try:
        findings = _by_name(run_doctor())
    finally:
        get_settings.cache_clear()

    assert findings["signing_key"].ok is True
    assert findings["schema"].ok is True
    assert findings["frozen_agents"].ok is True
    assert all(finding.ok for finding in findings.values()), findings


def test_doctor_flags_a_missing_signing_key(monkeypatch):
    monkeypatch.delenv("REGISTRY_SIGNING_KEY", raising=False)
    monkeypatch.delenv("REGISTRY_SIGNING_KEYS", raising=False)
    get_settings.cache_clear()
    try:
        findings = _by_name(run_doctor())
    finally:
        get_settings.cache_clear()

    assert findings["signing_key"].ok is False
    assert "no signing key" in findings["signing_key"].detail


def test_doctor_flags_a_frozen_agent_as_a_state_finding(client):
    client.post(
        "/v1/agents",
        json={
            "name": "claim-triage",
            "tenant": "denizbank",
            "owner_team": "hasar-operasyon",
            "purpose": "Hasar ihbarını branşa ve uzmanlığa yönlendirir",
        },
    )
    from .conftest import SECURITY

    client.post(
        "/v1/agents/denizbank/claim-triage:freeze",
        json={"reason": "doctor check"},
        headers=SECURITY,
    )

    findings = _by_name(run_doctor())

    assert findings["frozen_agents"].ok is False
    assert "denizbank/claim-triage" in findings["frozen_agents"].detail


def test_cli_doctor_exits_non_zero_when_something_is_wrong(monkeypatch, capsys):
    monkeypatch.delenv("REGISTRY_SIGNING_KEY", raising=False)
    monkeypatch.delenv("REGISTRY_SIGNING_KEYS", raising=False)
    get_settings.cache_clear()
    try:
        code = cli.main(["doctor"])
    finally:
        get_settings.cache_clear()

    out = capsys.readouterr().out
    assert code == 1
    assert "[✗] signing_key" in out
    assert "problem(s)" in out
