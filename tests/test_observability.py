"""Request-id, erişim logu ve opsiyonel telemetri."""

from __future__ import annotations

import json
import logging

from agent_registry.api import app
from agent_registry.observability import setup_telemetry


def test_request_id_is_echoed(anon_client):
    r = anon_client.get("/healthz", headers={"X-Request-ID": "custom-123"})

    assert r.headers["x-request-id"] == "custom-123"


def test_request_id_is_generated_when_missing(anon_client):
    r = anon_client.get("/healthz")

    request_id = r.headers["x-request-id"]
    assert len(request_id) == 32
    assert all(character in "0123456789abcdef" for character in request_id)


def test_access_log_is_a_json_line(anon_client, caplog):
    caplog.set_level(logging.INFO, logger="agent_registry.access")

    anon_client.get("/healthz")

    records = [record for record in caplog.records if record.name == "agent_registry.access"]
    assert records
    payload = json.loads(records[-1].getMessage())
    assert payload["path"] == "/healthz"
    assert payload["status"] == 200
    assert payload["method"] == "GET"
    assert "request_id" in payload
    assert "duration_ms" in payload


def test_telemetry_is_optional_and_does_not_raise():
    assert setup_telemetry(app) in (True, False)
