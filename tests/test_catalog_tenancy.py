"""Kiracı kapsamlı kataloglar: global + kiracıya özel birleşim."""

from __future__ import annotations

from agent_registry import service, store


def test_tenant_catalog_is_merged_with_global(security_client, client):
    assert (
        security_client.put(
            "/v1/catalogs/tools/global_tool", json={"owner": "platform"}
        ).status_code
        == 200
    )
    assert (
        security_client.put(
            "/v1/catalogs/tools/other_only?tenant=other", json={"owner": "platform"}
        ).status_code
        == 200
    )

    denizbank = {t["name"] for t in client.get("/v1/catalogs/tools").json()["tools"]}
    other = {
        t["name"] for t in security_client.get("/v1/catalogs/tools?tenant=other").json()["tools"]
    }

    assert "global_tool" in denizbank
    assert "other_only" not in denizbank
    assert {"global_tool", "other_only"} <= other


def test_publisher_cannot_write_another_tenant_catalog(client):
    r = client.put("/v1/catalogs/tools/other_tool?tenant=other", json={"owner": "platform"})

    assert r.status_code == 403
    assert r.json()["error"] == "forbidden_tenant"


def test_tenant_specific_record_shadows_global(security_client):
    security_client.put("/v1/catalogs/tools/shared", json={"owner": "global-owner"})
    security_client.put("/v1/catalogs/tools/shared?tenant=other", json={"owner": "other-owner"})

    tools = {
        t["name"]: t for t in security_client.get("/v1/catalogs/tools?tenant=other").json()["tools"]
    }

    assert tools["shared"]["owner"] == "other-owner"
    assert tools["shared"]["tenant"] == "other"


def test_gate_reads_tenant_scoped_catalog():
    store.upsert_tool("*", "global_tool", "platform")
    store.upsert_tool("other", "other_only", "platform")

    denizbank = service.load_catalog_data("denizbank")
    other = service.load_catalog_data("other")

    assert "other_only" not in {t["name"] for t in denizbank["tools"]["tools"]}
    assert "other_only" in {t["name"] for t in other["tools"]["tools"]}


def test_read_endpoints_show_the_versioned_baseline_with_its_source(client):
    """Okuma uçları kapının gördüğü birleşimi döndürür; `source` katmanı söyler."""
    tools = {t["name"]: t for t in client.get("/v1/catalogs/tools").json()["tools"]}
    assert tools["kb_search"]["source"] == "catalog"
    assert tools["kb_search"]["required_scopes"] == ["kb:read"]

    assert client.put("/v1/catalogs/tools/kb_search", json={"owner": "platform"}).status_code == 200
    tools = {t["name"]: t for t in client.get("/v1/catalogs/tools").json()["tools"]}
    assert tools["kb_search"]["source"] == "registry"
