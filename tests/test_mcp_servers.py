"""MCP sunucusu birinci sınıf nesne: araç artık hangi sunucudan geldiğini söyleyebilir.

Sunucu kimliği (taşıma, uç, parmak izi) bugüne kadar yalnız runner'ın `mcp.lock.json` dosyasında,
Git'te duruyordu. Registry onu bilmiyordu; yani "bu aracı kim sunuyor" sorusunun cevabı denetim
izinde değil, birinin diskindeydi.
"""

from __future__ import annotations

APPROVED = "sha256:" + "a" * 64


def _server(client, name: str = "policy-mcp", **overrides):
    body = {
        "transport": "http",
        "endpoint": "https://mcp.internal/policy",
        "fingerprint": "fp-policy-1",
        **overrides,
    }
    return client.put(f"/v1/catalogs/servers/{name}", json=body)


def test_a_server_is_registered_with_its_fingerprint_and_audited(client, security_client):
    assert _server(client).status_code == 200

    servers = {s["name"]: s for s in client.get("/v1/catalogs/servers").json()["servers"]}
    entry = servers["policy-mcp"]
    assert entry["transport"] == "http"
    assert entry["endpoint"] == "https://mcp.internal/policy"
    assert entry["fingerprint"] == "fp-policy-1"
    assert entry["status"] == "approved"

    actions = [e["action"] for e in security_client.get("/v1/audit").json()["events"]]
    assert "catalog.server.upsert" in actions


def test_a_stdio_server_may_use_a_command_as_its_endpoint(client):
    response = client.put(
        "/v1/catalogs/servers/kb-mcp",
        json={
            "transport": "stdio",
            "endpoint": "uvx mcp-kb --root /srv/kb",
            "fingerprint": "fp-kb",
        },
    )

    assert response.status_code == 200
    assert response.json()["transport"] == "stdio"


def test_an_unknown_transport_is_refused(client):
    response = _server(client, transport="carrier-pigeon")

    assert response.status_code == 422
    assert response.json()["error"] == "unknown_transport"


def test_a_tool_is_attached_to_its_server(client):
    _server(client)
    response = client.put(
        "/v1/catalogs/tools/policy_lookup",
        json={"owner": "platform", "server": "policy-mcp"},
    )

    assert response.status_code == 200
    entry = {t["name"]: t for t in client.get("/v1/catalogs/tools").json()["tools"]}[
        "policy_lookup"
    ]
    assert entry["server"] == "policy-mcp"


def test_a_tool_from_an_unregistered_server_is_refused(client):
    """Sunucusu kayıtsız bir araç sessizce kataloğa girmemeli."""
    response = client.put(
        "/v1/catalogs/tools/ghost_tool",
        json={"owner": "platform", "server": "nobody-registered-this"},
    )

    assert response.status_code == 422
    assert response.json()["error"] == "unknown_server"
    assert "nobody-registered-this" not in [
        t["name"] for t in client.get("/v1/catalogs/tools").json()["tools"]
    ]


def test_server_detail_lists_its_tools(client):
    _server(client)
    client.put(
        "/v1/catalogs/tools/policy_lookup", json={"owner": "platform", "server": "policy-mcp"}
    )
    client.put("/v1/catalogs/tools/claim_read", json={"owner": "platform", "server": "policy-mcp"})

    detail = client.get("/v1/catalogs/servers/policy-mcp").json()

    assert [t["name"] for t in detail["tools"]] == ["claim_read", "policy_lookup"]


def test_revoking_a_server_is_recorded_and_needs_security(client, security_client):
    _server(client)
    assert client.delete("/v1/catalogs/servers/policy-mcp").status_code == 403

    revoked = security_client.delete("/v1/catalogs/servers/policy-mcp?tenant=denizbank")
    assert revoked.status_code == 200
    entry = {s["name"]: s for s in client.get("/v1/catalogs/servers").json()["servers"]}[
        "policy-mcp"
    ]
    assert entry["status"] == "revoked"


def test_revoking_an_unregistered_server_is_404(client, security_client):
    response = security_client.delete("/v1/catalogs/servers/never-existed")

    assert response.status_code == 404
    assert response.json()["error"] == "server_not_found"


def test_the_server_list_counts_its_tools(client):
    _server(client)
    client.put(
        "/v1/catalogs/tools/policy_lookup", json={"owner": "platform", "server": "policy-mcp"}
    )

    entry = {s["name"]: s for s in client.get("/v1/catalogs/servers").json()["servers"]}[
        "policy-mcp"
    ]

    assert entry["tools"] == 1


def test_a_shipped_server_and_its_file_tools_are_readable(client):
    """Sürümlenmiş sunucu dosyası registry satırı olmadan da okunur ve araçlarını sayar."""
    detail = client.get("/v1/catalogs/servers/kb-mcp").json()

    assert detail["source"] == "catalog"
    assert [t["name"] for t in detail["tools"]] == ["doc_fetch", "kb_search"]

    impact = client.get("/v1/catalogs/servers/kb-mcp/impact").json()
    assert impact["tools"] == ["doc_fetch", "kb_search"]
