"""Şema gözlemleri: canlı MCP sunucusu ile onaylı şema ayrıştığında registry bunu bilir.

Bugüne kadar drift yalnız runner kilit yazarken fark ediliyordu — yani hiç çalışmayan bir sunucu
sessizce farklı şema sunabilirdi. Gözlem ucu bunu denetim izine ve arayüze taşır.
"""

from __future__ import annotations

from agent_registry import store

APPROVED = "sha256:" + "a" * 64
LIVE = "sha256:" + "b" * 64


def _approve(client, name: str = "kb_search", *, scopes=("kb:read",)):
    response = client.put(
        f"/v1/catalogs/tools/{name}",
        json={"owner": "platform", "schema_hash": APPROVED, "required_scopes": list(scopes)},
    )
    assert response.status_code == 200, response.text


def test_an_observation_that_matches_the_approval_is_not_drift(client):
    _approve(client)

    response = client.post(
        "/v1/catalogs/tools/kb_search/observations",
        json={"schema_hash": APPROVED, "server": "http://mcp.internal/kb", "fingerprint": "fp1"},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["approved"] is True
    assert body["drifted"] is False
    assert body["observed"]["schema_hash"] == APPROVED


def test_a_changed_schema_is_recorded_as_drift_and_audited(client, security_client):
    _approve(client)

    body = client.post(
        "/v1/catalogs/tools/kb_search/observations",
        json={"schema_hash": LIVE, "server": "http://mcp.internal/kb", "fingerprint": "fp2"},
    ).json()

    assert body["drifted"] is True
    assert body["approved_hash"] == APPROVED

    events = security_client.get("/v1/audit?object_type=tool").json()["events"]
    actions = [event["action"] for event in events]
    assert "tool.schema_drift" in actions
    drift = next(event for event in events if event["action"] == "tool.schema_drift")
    assert drift["before_hash"] == APPROVED
    assert drift["after_hash"] == LIVE
    assert drift["detail"]["tenant"] == "denizbank"


def test_the_catalog_list_flags_the_drift_without_asking_again(client):
    """Arayüz tek istekle rozeti çizebilmeli: katalog okuması son gözlemi taşır."""
    _approve(client)
    client.post("/v1/catalogs/tools/kb_search/observations", json={"schema_hash": LIVE})

    entry = {t["name"]: t for t in client.get("/v1/catalogs/tools").json()["tools"]}["kb_search"]

    assert entry["drift"] is True
    assert entry["observed_hash"] == LIVE
    assert entry["schema_hash"] == APPROVED


def test_observations_are_listed_newest_first_with_the_approved_hash(client):
    _approve(client)
    for digest in (APPROVED, LIVE, APPROVED):
        client.post("/v1/catalogs/tools/kb_search/observations", json={"schema_hash": digest})

    body = client.get("/v1/catalogs/tools/kb_search/observations").json()

    assert body["approved_hash"] == APPROVED
    assert body["observed_hash"] == APPROVED  # en son gözlem
    assert body["drifted"] is False
    assert [row["schema_hash"] for row in body["observations"]] == [APPROVED, LIVE, APPROVED]


def test_an_unapproved_tool_may_still_be_observed(client):
    """Onay yoksa gözlem yine yazılır; 'onaylı mı' sorusu cevapsız kalır, uydurulmaz."""
    client.put("/v1/catalogs/tools/pending_tool", json={"owner": "platform"})

    body = client.post(
        "/v1/catalogs/tools/pending_tool/observations", json={"schema_hash": LIVE}
    ).json()

    assert body["approved"] is None
    assert body["drifted"] is False


def test_observing_a_tool_outside_the_catalog_is_404(client):
    response = client.post("/v1/catalogs/tools/ghost/observations", json={"schema_hash": LIVE})

    assert response.status_code == 404
    assert response.json()["error"] == "tool_not_found"


def test_a_runtime_key_may_report_an_observation(runtime_client):
    """Gözlemi üreten runtime'dır; bu uç runtime rolüne açık olmalı."""
    runtime_client.put  # noqa: B018 — okunabilirlik: aynı istemci publish edemez
    response = runtime_client.post(
        "/v1/catalogs/tools/ghost/observations", json={"schema_hash": LIVE}
    )
    # Katalogda olmadığı için 404; 403 olsaydı rol kapısına takılırdı.
    assert response.status_code == 404


def test_the_drift_observation_is_visible_to_security(client, security_client):
    _approve(client)
    client.post("/v1/catalogs/tools/kb_search/observations", json={"schema_hash": LIVE})

    tools = {
        t["name"]: t
        for t in security_client.get("/v1/catalogs/tools?tenant=denizbank").json()["tools"]
    }

    assert tools["kb_search"]["drift"] is True
    assert store.list_tools("denizbank")[0]["observed_hash"] == LIVE
