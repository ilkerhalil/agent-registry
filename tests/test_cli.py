"""CLI testleri — `agent-registry gate` dahil tüm komutlar."""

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
    assert len(payload["checks"]) == 8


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
