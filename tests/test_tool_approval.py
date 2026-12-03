"""Araç onayı: şema hash'i ve kapsamlar registry'de tutulur.

Onay, aracın adına değil *şemasına* bağlanır. Aynı ad altında değişen bir MCP
şeması, onaylı sayılmaz; çalıştırma katmanı da (agent-runner) kilidini bu
kayıttan üretir.
"""

from __future__ import annotations

HASH = "sha256:" + "a" * 64


def _approve(client, name: str, *, schema_hash: str | None = HASH, scopes=None):
    body = {"owner": "platform", "description": "search"}
    if schema_hash is not None:
        body["schema_hash"] = schema_hash
    if scopes is not None:
        body["required_scopes"] = scopes
    return client.put(f"/v1/catalogs/tools/{name}", json=body)


def test_tool_approval_is_stored_and_returned(client):
    assert _approve(client, "kb.search", scopes=["kb:read"]).status_code == 200

    tools = {tool["name"]: tool for tool in client.get("/v1/catalogs/tools").json()["tools"]}
    entry = tools["kb.search"]
    assert entry["schema_hash"] == HASH
    assert entry["required_scopes"] == ["kb:read"]


def test_owner_update_does_not_wipe_the_approval(client):
    _approve(client, "kb.search", scopes=["kb:read"])
    client.put(
        "/v1/catalogs/tools/kb.search",
        json={"owner": "support-ops", "description": "renamed owner"},
    )

    entry = {t["name"]: t for t in client.get("/v1/catalogs/tools").json()["tools"]}["kb.search"]
    assert entry["owner"] == "support-ops"
    assert entry["schema_hash"] == HASH
    assert entry["required_scopes"] == ["kb:read"]


def test_approval_can_be_revoked(client):
    _approve(client, "kb.search")
    assert client.delete("/v1/catalogs/tools/kb.search/approval").status_code == 200

    entry = {t["name"]: t for t in client.get("/v1/catalogs/tools").json()["tools"]}["kb.search"]
    assert entry["schema_hash"] is None
    assert entry["required_scopes"] is None


def test_revoking_an_unknown_tool_is_404(client):
    assert client.delete("/v1/catalogs/tools/ghost/approval").status_code == 404


def test_runtime_role_cannot_approve_tools(runtime_client):
    assert (
        runtime_client.put(
            "/v1/catalogs/tools/kb.search",
            json={"owner": "platform", "schema_hash": HASH},
        ).status_code
        == 403
    )


def test_approval_is_revocable_by_the_security_role(security_client):
    client_ = security_client
    assert (
        client_.put(
            "/v1/catalogs/tools/kb.search",
            json={"owner": "platform", "schema_hash": HASH, "required_scopes": ["kb:read"]},
        ).status_code
        == 200
    )
    assert client_.delete("/v1/catalogs/tools/kb.search/approval").status_code == 200


def test_short_schema_hashes_are_rejected(client):
    assert (
        client.put(
            "/v1/catalogs/tools/kb.search",
            json={"owner": "platform", "schema_hash": "abc"},
        ).status_code
        == 422
    )
