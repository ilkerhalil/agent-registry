"""Yetenek üst verisi: aracın ne yaptığı, hangi veri sınıfı, production mu — ve çağıranlar.

Politika ihracı yedi kuralı koşarken bu alanlara bakar; alanlar sessizce kaybolursa kural 2/3/5
"bilinmiyor"a düşer ve hiç ateşlenmez. Bu yüzden kayıt, okuma ve "verilmeyen alan öncekini korur"
davranışı burada çivilenir.
"""

from __future__ import annotations

import pytest

BASE = "/v1/catalogs/tools/clean_read"


def _tool(client, **extra):
    body = {"owner": "platform", "description": "Read something", "required_scopes": []}
    body.update(extra)
    return client.put(BASE, json=body)


def test_a_tool_records_its_capability_metadata(client):
    response = _tool(
        client,
        kind="write",
        data_class="pii",
        production=True,
        version="1.2.0",
    )

    assert response.status_code == 200
    row = next(
        t for t in client.get("/v1/catalogs/tools").json()["tools"] if t["name"] == "clean_read"
    )
    assert row["kind"] == "write"
    assert row["data_class"] == "pii"
    assert row["production"] is True
    assert row["version"] == "1.2.0"


def test_an_unknown_kind_or_data_class_is_refused(client):
    assert _tool(client, kind="execute").status_code == 422
    assert _tool(client, data_class="secret").status_code == 422


def test_omitting_the_metadata_keeps_what_was_recorded(client):
    assert _tool(client, kind="read", data_class="internal", production=False).status_code == 200

    assert _tool(client, description="renamed").status_code == 200

    row = next(
        t for t in client.get("/v1/catalogs/tools").json()["tools"] if t["name"] == "clean_read"
    )
    assert row["kind"] == "read"
    assert row["data_class"] == "internal"
    assert row["production"] is False
    assert row["description"] == "renamed"


def test_a_known_kind_can_be_changed(client):
    assert _tool(client, kind="read").status_code == 200
    assert _tool(client, kind="write").status_code == 200

    row = next(
        t for t in client.get("/v1/catalogs/tools").json()["tools"] if t["name"] == "clean_read"
    )
    assert row["kind"] == "write"


def test_a_model_records_its_pinned_version(client):
    response = client.put(
        "/v1/catalogs/models/large-reasoner",
        json={
            "provider": "cloud",
            "note": "pinned",
            "version": "2026-11",
            "released_at": "2026-11-10",
            "rolling": False,
        },
    )

    assert response.status_code == 200
    row = next(
        m
        for m in client.get("/v1/catalogs/models").json()["models"]
        if m["name"] == "large-reasoner"
    )
    assert row["version"] == "2026-11"
    assert str(row["released_at"]) == "2026-11-10"
    assert row["rolling"] is False


def test_a_rolling_model_is_marked_as_such(client):
    assert (
        client.put(
            "/v1/catalogs/models/frontier-preview",
            json={"provider": "cloud", "rolling": True},
        ).status_code
        == 200
    )
    row = next(
        m
        for m in client.get("/v1/catalogs/models").json()["models"]
        if m["name"] == "frontier-preview"
    )
    assert row["rolling"] is True
    assert row["version"] is None


@pytest.mark.parametrize("field", ["kind", "data_class"])
def test_the_metadata_fields_are_visible_in_the_audit_trail(client, security_client, field):
    assert _tool(client, **{field: "read" if field == "kind" else "public"}).status_code == 200
    events = security_client.get("/v1/audit", params={"object_type": "tool"}).json()["events"]
    upserts = [e for e in events if e["action"] == "catalog.tool.upsert"]
    assert upserts and upserts[-1]["detail"][field] in ("read", "public")
