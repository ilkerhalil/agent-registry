"""CLI testleri — `docket gate` dahil tüm komutlar."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from agent_registry import cli, store
from agent_registry.config import Settings, get_settings
from agent_registry.eval_attestation import build_attestation
from agent_registry.signers import HmacSigner

from .conftest import EVAL, MANIFEST


def _files(tmp_path, manifest=None, eval_result=None):
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest or MANIFEST), encoding="utf-8")
    if eval_result is None:
        return manifest_path, None
    eval_path = tmp_path / "eval.json"
    eval_path.write_text(json.dumps(eval_result), encoding="utf-8")
    return manifest_path, eval_path


def test_gate_passes_for_valid_manifest(tmp_path, capsys):
    manifest, eval_result = _files(tmp_path, eval_result=EVAL)

    code = cli.main(
        [
            "gate",
            "--manifest",
            str(manifest),
            "--eval-result",
            str(eval_result),
        ]
    )

    out = capsys.readouterr().out
    assert code == 0
    assert "RESULT: PASS" in out
    assert "[PASS]" in out


def test_gate_fails_on_unknown_tool(tmp_path, capsys):
    manifest, eval_result = _files(
        tmp_path, dict(MANIFEST, tools=["policy_lookup", "yok_arac"]), eval_result=EVAL
    )

    code = cli.main(["gate", "--manifest", str(manifest), "--eval-result", str(eval_result)])

    assert code == 1
    assert "RESULT: FAIL" in capsys.readouterr().out


def test_gate_json_output_is_machine_readable(tmp_path, capsys):
    manifest, eval_result = _files(tmp_path, eval_result=EVAL)

    cli.main(
        [
            "gate",
            "--manifest",
            str(manifest),
            "--eval-result",
            str(eval_result),
            "--json",
        ]
    )

    payload = json.loads(capsys.readouterr().out)
    assert payload["passed"] is True
    assert len(payload["checks"]) == 10


def test_gate_without_eval_result_fails(tmp_path, capsys):
    manifest, _ = _files(tmp_path)

    code = cli.main(["gate", "--manifest", str(manifest)])

    assert code == 1
    assert "RESULT: FAIL" in capsys.readouterr().out


def test_gate_uses_registry_for_conflicts(tmp_path, client):
    # Ajan kayıtlıyken kapı DB yolunu da çalıştırır (çakışma yoksa geçer).
    client.post(
        "/v1/agents",
        json={
            "name": "claim-triage",
            "tenant": "denizbank",
            "owner_team": "hasar-operasyon",
            "purpose": "Hasar ihbarını branşa ve uzmanlığa yönlendirir",
        },
    )
    manifest, eval_result = _files(tmp_path, eval_result=EVAL)

    code = cli.main(["gate", "--manifest", str(manifest), "--eval-result", str(eval_result)])

    assert code == 0


def test_agents_lists_inventory(tmp_path, client, capsys):
    client.post(
        "/v1/agents",
        json={
            "name": "claim-triage",
            "tenant": "denizbank",
            "owner_team": "hasar-operasyon",
            "purpose": "Hasar ihbarını branşa ve uzmanlığa yönlendirir",
        },
    )

    assert cli.main(["agents", "--tenant", "denizbank"]) == 0
    assert "claim-triage" in capsys.readouterr().out


def test_init_db_applies_schema(capsys):
    assert cli.main(["init-db"]) == 0
    assert "schema applied" in capsys.readouterr().out


def test_serve_refuses_without_api_keys():
    with pytest.MonkeyPatch.context() as mp:
        mp.delenv("REGISTRY_API_KEYS", raising=False)
        get_settings.cache_clear()
        assert cli.main(["serve"]) == 2
    # Ortam değişkeni geri geldikten SONRA önbelleği temizle.
    get_settings.cache_clear()


def test_signing_key_has_no_baked_in_default():
    # Kodsal varsayılan anahtar geri gelirse bu test düşer.
    assert Settings.model_fields["registry_signing_key"].default == ""


def test_serve_refuses_without_signing_key(monkeypatch):
    settings = SimpleNamespace(
        api_keys={"test-key": object()},
        signing_backend="hmac",
        registry_signing_key="",
    )
    monkeypatch.setattr(cli, "get_settings", lambda: settings)

    assert cli.main(["serve"]) == 2


def test_gate_fails_closed_when_db_is_unreachable(tmp_path, capsys, monkeypatch):
    manifest, eval_result = _files(tmp_path, eval_result=EVAL)

    def unreachable(_tenant):
        raise RuntimeError("connection refused")

    monkeypatch.setattr(store, "active_scopes_by_team", unreachable)

    code = cli.main(["gate", "--manifest", str(manifest), "--eval-result", str(eval_result)])

    out = capsys.readouterr().out
    assert code == 1
    assert "[FAIL] scope_conflict" in out
    assert "connection refused" in out


def test_gate_accepts_signed_eval_without_requiring_attestation(tmp_path, capsys):
    payload = dict(EVAL)
    payload["attestation"] = build_attestation(
        payload, HmacSigner(get_settings().registry_signing_key)
    )
    manifest, eval_result = _files(tmp_path, eval_result=payload)

    code = cli.main(["gate", "--manifest", str(manifest), "--eval-result", str(eval_result)])

    out = capsys.readouterr().out
    assert code == 0, out
    assert "[PASS] eval_evidence" in out


def test_gate_rejects_signed_eval_from_another_key(tmp_path, capsys):
    payload = dict(EVAL)
    payload["attestation"] = build_attestation(payload, HmacSigner("baska-anahtar"))
    manifest, eval_result = _files(tmp_path, eval_result=payload)

    code = cli.main(["gate", "--manifest", str(manifest), "--eval-result", str(eval_result)])

    assert code == 1
    assert "[FAIL] eval_evidence" in capsys.readouterr().out


def test_no_db_is_explicitly_unverified_and_fails(tmp_path, capsys):
    manifest, eval_result = _files(tmp_path, eval_result=EVAL)

    code = cli.main(
        ["gate", "--manifest", str(manifest), "--eval-result", str(eval_result), "--no-db"]
    )

    out = capsys.readouterr().out
    assert code == 1
    assert "[FAIL] scope_conflict" in out
    assert "--no-db" in out


def test_parser_requires_a_command():
    with pytest.raises(SystemExit):
        cli.main([])


def test_explain_prints_a_stored_decision(capsys):
    store.insert_decision(
        decision_id="dec_cli_1",
        actor="ci-bot",
        tenant="denizbank",
        method="POST",
        path="/v1/agents",
        status=422,
        code="invalid_request",
        message="request body failed validation",
        detail={"fields": [{"loc": "body.name", "msg": "Field required"}]},
    )
    code = cli.main(["explain", "dec_cli_1"])
    out = capsys.readouterr().out
    assert code == 0
    assert "invalid_request" in out
    assert "body.name" in out


def test_explain_unknown_id_fails(capsys):
    assert cli.main(["explain", "dec_missing"]) == 1
    assert "decision not found" in capsys.readouterr().err


def test_explain_last_without_rows_says_so(capsys):
    assert cli.main(["explain", "--last"]) == 1
    assert "no decisions recorded yet" in capsys.readouterr().err


def test_decisions_prune_refuses_zero_without_confirmation(capsys):
    assert cli.main(["decisions", "prune", "--keep-days", "0"]) == 2
    assert "refusing" in capsys.readouterr().err


def test_gate_runs_the_same_policies_as_promotion(tmp_path, capsys):
    """CI ile terfi ayrışmasın: aynı kural dosyası, aynı karar."""
    manifest, eval_result = _files(tmp_path, eval_result=EVAL)
    permissive = tmp_path / "permissive.yaml"
    permissive.write_text("max_budget_usd_per_task: 1.0\n", encoding="utf-8")
    strict = tmp_path / "strict.yaml"
    strict.write_text("min_success_rate: 0.99\n", encoding="utf-8")

    assert (
        cli.main(
            [
                "gate",
                "--manifest",
                str(manifest),
                "--eval-result",
                str(eval_result),
                "--policy",
                str(permissive),
            ]
        )
        == 0
    )
    assert "policy" in capsys.readouterr().out

    code = cli.main(
        [
            "gate",
            "--manifest",
            str(manifest),
            "--eval-result",
            str(eval_result),
            "--policy",
            str(strict),
        ]
    )
    out = capsys.readouterr().out
    assert code == 1
    assert "[FAIL] policy" in out
    assert "below policy minimum" in out


def test_gate_refuses_a_policy_with_a_typo(tmp_path, capsys):
    manifest, eval_result = _files(tmp_path, eval_result=EVAL)
    typo = tmp_path / "typo.yaml"
    typo.write_text("max_budget_usd_per_taskk: 1.0\n", encoding="utf-8")

    with pytest.raises(SystemExit) as excinfo:
        cli.main(
            [
                "gate",
                "--manifest",
                str(manifest),
                "--eval-result",
                str(eval_result),
                "--policy",
                str(typo),
            ]
        )

    assert excinfo.value.code == 2
    assert "unknown rule" in capsys.readouterr().err


def test_cost_reports_zero_for_an_unknown_tenant(capsys):
    assert cli.main(["cost", "--tenant", "nobody"]) == 0
    out = capsys.readouterr().out
    assert "nobody: $0.000000 over 0 run(s)" in out


def _seeded_agent(client):
    client.post(
        "/v1/agents",
        json={
            "name": "claim-triage",
            "tenant": "denizbank",
            "owner_team": "hasar-operasyon",
            "purpose": "Hasar ihbarını branşa yönlendirir",
        },
    )
    client.post("/v1/agents/denizbank/claim-triage/versions", json={"manifest": dict(MANIFEST)})
    client.post("/v1/agents/denizbank/claim-triage/versions/2.3.1:validate", json=EVAL)
    assert (
        client.post(
            "/v1/agents/denizbank/claim-triage/versions/2.3.1:promote", json={"env": "prod"}
        ).status_code
        == 200
    )


def test_agent_shows_the_active_version_and_its_scopes(client, capsys):
    """UI'ın detay ekranındaki soru komut satırında da cevaplanabilmeli."""
    _seeded_agent(client)

    assert cli.main(["agent", "denizbank/claim-triage"]) == 0

    out = capsys.readouterr().out
    assert "denizbank/claim-triage  running" in out
    assert "2.3.1" in out
    assert "claims:read" in out
    assert "hasar-operasyon" in out


def test_agent_json_carries_the_versions_too(client, capsys):
    _seeded_agent(client)

    assert cli.main(["agent", "denizbank/claim-triage", "--json"]) == 0

    body = json.loads(capsys.readouterr().out)
    assert body["active"]["semver"] == "2.3.1"
    assert body["versions"][0]["semver"] == "2.3.1"


def test_agent_without_a_slash_exits_2(capsys):
    assert cli.main(["agent", "claim-triage"]) == 2
    assert "give <tenant>/<name>" in capsys.readouterr().err


def test_unknown_agent_exits_2(client, capsys):
    assert cli.main(["agent", "denizbank/not-here"]) == 2
    assert "not found" in capsys.readouterr().err


def test_frozen_prints_a_header_and_marks_a_tenant_freeze(client, capsys):
    """`acme *` bir satır: kiracı geneli. Başlık olmadan iki kolon karışıyordu."""
    _seeded_agent(client)
    assert cli.main(["freeze", "denizbank/claim-triage", "--reason", "incident"]) == 0
    assert cli.main(["freeze", "--tenant", "denizbank", "--reason", "leak"]) == 0
    capsys.readouterr()

    assert cli.main(["frozen"]) == 0

    lines = capsys.readouterr().out.splitlines()
    assert lines[0].split() == ["tenant", "agent", "since", "reason"]
    rows = [line.split() for line in lines[1:]]
    assert [row[0] for row in rows] == ["denizbank", "denizbank"]
    assert {rows[0][1], rows[1][1]} == {"*", "claim-triage"}
    assert {rows[0][-1], rows[1][-1]} == {"leak", "incident"}
