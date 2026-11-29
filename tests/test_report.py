"""Operasyon raporu."""

from __future__ import annotations

import json

from agent_registry import cli

from .conftest import EVAL, MANIFEST

BASE = "/v1/agents/denizbank/claim-triage"


def _register(client):
    return client.post(
        "/v1/agents",
        json={
            "name": "claim-triage",
            "tenant": "denizbank",
            "owner_team": "hasar-operasyon",
            "purpose": "Hasar ihbarını branşa ve uzmanlığa yönlendirir",
        },
    )


def _report(capsys) -> dict:
    assert cli.main(["report", "--tenant", "denizbank"]) == 0
    return json.loads(capsys.readouterr().out)


def test_report_counts_agents_without_an_active_version(client, capsys):
    _register(client)

    report = _report(capsys)

    assert report["agents"] == 1
    assert report["orphan_no_active"] == 1
    assert report["unowned"] == 1
    assert report["blocked"] == 0
    assert report["coverage"]["coverage_ratio"] == 0


def test_report_clears_orphan_once_a_version_is_active(client, capsys):
    _register(client)
    client.post(f"{BASE}/versions", json={"manifest": MANIFEST})
    client.post(f"{BASE}/versions/2.3.1:validate", json=EVAL)
    client.post(f"{BASE}/versions/2.3.1:promote", json={"env": "prod"})

    report = _report(capsys)

    assert report["orphan_no_active"] == 0
    assert report["versions"]["active"] == 1
    assert report["deployments"]["prod"] == 1
