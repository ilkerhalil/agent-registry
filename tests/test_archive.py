"""Audit arşivleme: dışa aktarır, silmez."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from agent_registry import cli, store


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


def test_archive_exports_events_without_deleting_them(client, tmp_path, capsys):
    _register(client)
    out = tmp_path / "audit.jsonl"
    before = (datetime.now(UTC) + timedelta(minutes=1)).isoformat()

    code = cli.main(["archive-audit", "--before", before, "--out", str(out)])

    assert code == 0
    assert "archived 1 event(s)" in capsys.readouterr().out
    rows = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert rows[0]["action"] == "agent.register"
    assert store.audit_events() != []


def test_archive_before_everything_is_empty(client, tmp_path):
    _register(client)
    out = tmp_path / "old.jsonl"
    before = (datetime.now(UTC) - timedelta(days=1)).isoformat()

    assert cli.main(["archive-audit", "--before", before, "--out", str(out)]) == 0
    assert out.read_text(encoding="utf-8") == ""


def test_archive_rejects_naive_timestamps(tmp_path, capsys):
    code = cli.main(
        ["archive-audit", "--before", "2026-11-01T00:00:00", "--out", str(tmp_path / "x")]
    )

    assert code == 2
    assert "timezone" in capsys.readouterr().err
