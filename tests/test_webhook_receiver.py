"""Webhook teslimatı gerçek bir HTTP alıcısına karşı."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from agent_registry import signing, store
from agent_registry.webhooks import deliver_once

SECRET = "receiver-secret-0123456789"


class _Receiver(BaseHTTPRequestHandler):
    received: list[tuple[bytes, str | None]] = []

    def do_POST(self):  # noqa: N802 - BaseHTTPRequestHandler sözleşmesi
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        self.received.append((body, self.headers.get("X-Registry-Signature")))
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args):  # noqa: D401 - gürültüyü kapat
        return


@pytest.fixture
def receiver():
    _Receiver.received = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Receiver)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()


def _webhook(security_client, port):
    return security_client.put(
        "/v1/webhooks/receiver",
        json={
            "url": f"http://127.0.0.1:{port}/hook",
            "secret": SECRET,
            "events": ["agent.register"],
        },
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


def test_delivery_reaches_a_real_http_receiver(client, security_client, receiver):
    assert _webhook(security_client, receiver).status_code == 200
    _register(client)

    result = deliver_once()

    assert result == {"delivered": 1, "failed": 0}
    assert len(_Receiver.received) == 1
    body, signature = _Receiver.received[0]
    assert signature is not None
    signing.verify(body.decode("utf-8"), signature, SECRET)
    assert json.loads(body)["action"] == "agent.register"
    assert store.due_webhook_deliveries() == []
