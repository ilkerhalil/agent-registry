"""Attestation sonucu: hangi sürüm çalıştı + nasıl bitti.

`outcome` göndermeyen eski istemciler 'unknown' olarak kaydedilir — başarı
varsayılmaz. Metrikler bu alandan beslenir, böylece "sürüm aktif mi" sorusu
"çalışıyor mu" sorusundan ayrılır.
"""

from __future__ import annotations

from agent_registry.db import connection
from agent_registry.manifest import AgentManifest

from .conftest import EVAL, MANIFEST

BASE = "/v1/agents/denizbank/claim-triage"
MANIFEST_HASH = AgentManifest.model_validate(MANIFEST).sha256()


def _promoted(client) -> None:
    client.post(
        "/v1/agents",
        json={
            "name": "claim-triage",
            "tenant": "denizbank",
            "owner_team": "hasar-operasyon",
            "purpose": "Hasar ihbarını branşa ve uzmanlığa yönlendirir",
        },
    )
    client.post(f"{BASE}/versions", json={"manifest": MANIFEST})
    assert client.post(f"{BASE}/versions/2.3.1:validate", json=EVAL).status_code == 200
    assert client.post(f"{BASE}/versions/2.3.1:promote", json={"env": "prod"}).status_code == 200


def _attest(runtime_client, run_id: str, **extra):
    body = {
        "version": "2.3.1",
        "manifest_hash": MANIFEST_HASH,
        "env": "prod",
        "run_id": run_id,
        **extra,
    }
    return runtime_client.post(f"{BASE}/attest", json=body)


def _row(run_id: str) -> dict:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT outcome, error_code, cost_usd FROM runtime_attestation WHERE run_id = %s",
            (run_id,),
        )
        return cur.fetchone()


def test_outcome_and_cost_are_recorded(client, runtime_client):
    _promoted(client)
    assert _attest(runtime_client, "run-ok", outcome="ok", cost_usd=0.000447).status_code == 200

    row = _row("run-ok")
    assert row["outcome"] == "ok"
    assert row["error_code"] is None
    assert float(row["cost_usd"]) == 0.000447


def test_failed_run_records_its_error_code(client, runtime_client):
    _promoted(client)
    assert (
        _attest(
            runtime_client,
            "run-failed",
            outcome="error",
            error_code="tool_not_allowed",
            cost_usd=0.0,
        ).status_code
        == 200
    )

    row = _row("run-failed")
    assert row["outcome"] == "error"
    assert row["error_code"] == "tool_not_allowed"


def test_legacy_client_without_outcome_is_not_counted_as_success(client, runtime_client):
    _promoted(client)
    assert _attest(runtime_client, "run-legacy").status_code == 200
    assert _row("run-legacy")["outcome"] == "unknown"


def test_unknown_outcome_value_is_rejected(client, runtime_client):
    _promoted(client)
    assert _attest(runtime_client, "run-bad", outcome="probably-fine").status_code == 422


def test_negative_cost_is_rejected(client, runtime_client):
    _promoted(client)
    assert _attest(runtime_client, "run-negative", outcome="ok", cost_usd=-1).status_code == 422


def test_audit_entry_carries_the_outcome(client, security_client, runtime_client):
    _promoted(client)
    _attest(runtime_client, "run-audited", outcome="error", error_code="budget_exceeded")

    events = security_client.get(
        "/v1/audit", params={"object_type": "version", "object_id": "denizbank/claim-triage@2.3.1"}
    ).json()["events"]
    attest_event = next(event for event in events if event["action"] == "version.attest")
    assert attest_event["detail"]["outcome"] == "error"
    assert attest_event["detail"]["error_code"] == "budget_exceeded"


def test_metrics_expose_the_outcome_split(client, security_client, runtime_client):
    _promoted(client)
    _attest(runtime_client, "run-m1", outcome="ok")
    _attest(runtime_client, "run-m2", outcome="error", error_code="grant_expired")

    text = security_client.get("/metrics").text
    lines = [
        line
        for line in text.splitlines()
        if line.startswith("agent_registry_attestation_outcomes_total{")
        and 'tenant="denizbank"' in line
    ]
    by_outcome = {
        ("ok" if 'outcome="ok"' in line else "error"): line.rsplit(" ", 1)[1] for line in lines
    }
    assert by_outcome == {"ok": "1", "error": "1"}
