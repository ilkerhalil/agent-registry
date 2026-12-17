"""Webhook outbox: audit olayı kuyruğa düşer, imzalı teslim edilir."""

from __future__ import annotations

from agent_registry import signing, store
from agent_registry.webhooks import deliver_once

BASE = "/v1/agents/denizbank/claim-triage"
SECRET = "webhook-secret-0123456789"


def _webhook(security_client, events, *, name="ops", tenant=None):
    url = f"/v1/webhooks/{name}" + (f"?tenant={tenant}" if tenant else "")
    return security_client.put(
        url, json={"url": "https://example.test/hook", "secret": SECRET, "events": events}
    )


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


def test_audit_event_is_queued_and_delivered_with_a_signature(client, security_client):
    assert _webhook(security_client, ["agent.register"]).status_code == 200
    _register(client)

    due = store.due_webhook_deliveries()
    assert len(due) == 1
    assert due[0]["action"] == "agent.register"

    calls = []

    def fake_transport(url, body, signature, timeout):
        calls.append((url, body, signature))

    result = deliver_once(transport=fake_transport)

    assert result == {"delivered": 1, "failed": 0}
    assert calls[0][0] == "https://example.test/hook"
    signing.verify(calls[0][1].decode("utf-8"), calls[0][2], SECRET)
    assert store.due_webhook_deliveries() == []


def test_failed_delivery_is_retried_later(client, security_client):
    _webhook(security_client, ["agent.register"])
    _register(client)

    def broken_transport(url, body, signature, timeout):
        raise RuntimeError("endpoint down")

    result = deliver_once(transport=broken_transport)

    assert result == {"delivered": 0, "failed": 1}
    assert store.due_webhook_deliveries() == []


def test_event_filter_is_respected(client, security_client):
    _webhook(security_client, ["version.promote"])
    _register(client)

    assert store.due_webhook_deliveries() == []


def test_webhook_is_tenant_scoped(client, security_client):
    _webhook(security_client, ["agent.register"], tenant="other")
    _register(client)

    assert store.due_webhook_deliveries() == []


def test_list_webhooks_does_not_leak_the_secret(security_client):
    _webhook(security_client, ["agent.register"])

    hooks = security_client.get("/v1/webhooks").json()["webhooks"]

    assert [hook["name"] for hook in hooks] == ["ops"]
    assert "secret" not in hooks[0]


def test_only_security_can_manage_webhooks(client):
    r = client.put(
        "/v1/webhooks/ops",
        json={"url": "https://example.test/hook", "secret": SECRET, "events": []},
    )

    assert r.status_code == 403


def test_a_link_local_webhook_target_is_refused_at_registration(client, security_client):
    """Bulut metadata ucu bir webhook kaydına hedef olamaz."""
    response = security_client.put(
        "/v1/webhooks/metadata",
        json={
            "url": "http://169.254.169.254/latest/meta-data/",
            "secret": SECRET,
            "events": ["agent.register"],
        },
    )

    assert response.status_code == 422
    assert response.json()["error"] == "invalid_webhook"


def test_allow_link_local_is_an_explicit_setting(client, security_client, monkeypatch):
    from agent_registry.config import get_settings

    monkeypatch.setattr(get_settings(), "webhook_allow_link_local", True, raising=False)

    response = security_client.put(
        "/v1/webhooks/metadata",
        json={
            "url": "http://169.254.169.254/latest/meta-data/",
            "secret": SECRET,
            "events": ["agent.register"],
        },
    )

    assert response.status_code == 200
