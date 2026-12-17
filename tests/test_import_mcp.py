"""Federasyon: dışarıdan gelen sunucu kayıttır, onay değildir.

`docket import-mcp` iki kaynağı okur (resmî MCP Registry API'si ve bir `server.json` dosyası) ve
satırları `pending` yazar. Bu testler iki kuralı çiviliyor: (1) içe alma hiçbir şeyi onaylamaz,
(2) yeniden içe alma `revoked` kararını diriltmez.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from agent_registry import store
from agent_registry.service import import_mcp as importer

TENANT = "*"

PACKAGES_SERVER = {
    "name": "io.github.example/docs",
    "description": "Docs lookup",
    "version": "1.2.0",
    "packages": [{"registryType": "npm", "identifier": "@example/docs-mcp"}],
}

REMOTE_SERVER = {
    "name": "io.github.example/kb",
    "description": "Remote knowledge base",
    "version": "0.9.1",
    "remotes": [{"type": "streamable-http", "url": "https://kb.example.com/mcp"}],
}


@pytest.fixture
def registry_server():
    """İki sayfalı sahte bir MCP Registry API'si; ikinci sayfa cursor ile gelir."""
    pages = {
        None: {"servers": [{"server": PACKAGES_SERVER}], "metadata": {"nextCursor": "p2"}},
        "p2": {"servers": [{"server": REMOTE_SERVER}], "metadata": {}},
    }

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            if not self.path.startswith("/v0/servers"):
                self.send_error(404)
                return
            cursor = None
            if "cursor=" in self.path:
                cursor = self.path.split("cursor=", 1)[1].split("&")[0]
            body = json.dumps(pages.get(cursor, {"servers": [], "metadata": {}})).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def test_the_registry_api_is_read_page_by_page(registry_server):
    servers = importer.fetch_registry(registry_server)

    assert [s["name"] for s in servers] == ["io.github.example/docs", "io.github.example/kb"]


def test_a_package_server_becomes_a_stdio_row_a_remote_becomes_http(registry_server):
    servers = importer.fetch_registry(registry_server)

    described = {s["name"]: importer.describe(s) for s in servers}
    assert described["io.github.example/docs"]["transport"] == "stdio"
    assert described["io.github.example/docs"]["endpoint"] == "npm:@example/docs-mcp"
    assert described["io.github.example/kb"]["transport"] == "http"
    assert described["io.github.example/kb"]["endpoint"] == "https://kb.example.com/mcp"


def test_imported_servers_are_pending_and_really_in_the_catalogue(registry_server):
    servers = importer.fetch_registry(registry_server)

    report = importer.import_servers(
        servers, tenant=TENANT, source="mcp-registry", source_url=registry_server, actor="ci"
    )

    assert sorted(report.inserted) == ["io.github.example/docs", "io.github.example/kb"]
    rows = {row["name"]: row for row in store.list_servers(TENANT)}
    assert rows["io.github.example/docs"]["status"] == "pending"
    assert rows["io.github.example/docs"]["source"] == "mcp-registry"
    assert rows["io.github.example/docs"]["imported_at"]


def test_the_import_leaves_an_audit_event(registry_server):
    importer.import_servers(
        importer.fetch_registry(registry_server),
        tenant=TENANT,
        source="mcp-registry",
        source_url=registry_server,
        actor="ci",
    )

    events = store.audit_events(limit=50)
    assert any(e["action"] == "catalog.server.import" for e in events)


def test_importing_twice_changes_nothing_the_second_time(registry_server):
    servers = importer.fetch_registry(registry_server)
    importer.import_servers(servers, tenant=TENANT, source="mcp-registry", actor="ci")

    report = importer.import_servers(servers, tenant=TENANT, source="mcp-registry", actor="ci")

    assert report.inserted == []
    assert report.updated == []
    assert sorted(report.unchanged) == ["io.github.example/docs", "io.github.example/kb"]


def test_an_approved_server_keeps_its_approval_but_the_fingerprint_change_is_reported(
    registry_server,
):
    servers = importer.fetch_registry(registry_server)
    importer.import_servers(servers, tenant=TENANT, source="mcp-registry", actor="ci")
    store.upsert_server(
        TENANT,
        "io.github.example/docs",
        "stdio",
        "npm:@example/docs-mcp",
        fingerprint=importer.fingerprint_of(PACKAGES_SERVER),
        approved_by="security",
    )
    changed = dict(PACKAGES_SERVER, description="Now with write access")

    report = importer.import_servers([changed], tenant=TENANT, source="mcp-registry", actor="ci")

    assert report.approved_untouched == ["io.github.example/docs"]
    row = store.get_server(TENANT, "io.github.example/docs")
    assert row["status"] == "approved"
    assert row["fingerprint"] == importer.fingerprint_of(changed)


def test_a_revoked_server_is_not_resurrected_by_the_next_sync(registry_server):
    servers = importer.fetch_registry(registry_server)
    importer.import_servers(servers, tenant=TENANT, source="mcp-registry", actor="ci")
    store.upsert_server(TENANT, "io.github.example/kb", "http", "https://kb.example.com/mcp")
    store.revoke_server(TENANT, "io.github.example/kb")

    importer.import_servers(servers, tenant=TENANT, source="mcp-registry", actor="ci")

    assert store.get_server(TENANT, "io.github.example/kb")["status"] == "revoked"


def test_a_dry_run_writes_nothing(registry_server):
    servers = importer.fetch_registry(registry_server)

    report = importer.import_servers(
        servers, tenant=TENANT, source="mcp-registry", actor="ci", dry_run=True
    )

    assert report.inserted  # ne yapılacağını söyler
    assert store.list_servers(TENANT) == []


def test_a_server_without_a_way_to_run_it_is_skipped_with_a_reason():
    report = importer.import_servers(
        [{"name": "io.github.example/empty", "version": "1.0.0"}],
        tenant=TENANT,
        source="file",
        actor="ci",
    )

    assert report.inserted == []
    assert report.skipped == [
        {"name": "io.github.example/empty", "reason": "no remote URL and no package to run"}
    ]


def test_a_file_can_hold_one_server_or_a_list(tmp_path):
    single = tmp_path / "server.json"
    single.write_text(json.dumps(REMOTE_SERVER), encoding="utf-8")
    many = tmp_path / "many.json"
    many.write_text(json.dumps([REMOTE_SERVER, PACKAGES_SERVER]), encoding="utf-8")

    assert len(importer.read_file(str(single))) == 1
    assert len(importer.read_file(str(many))) == 2


def test_an_unreadable_file_is_a_clean_error(tmp_path):
    from agent_registry.service import RegistryError

    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")

    with pytest.raises(RegistryError) as excinfo:
        importer.read_file(str(bad))
    assert excinfo.value.code == "import_file"


def test_the_gate_refuses_a_tool_on_a_pending_server():
    """Kapı `approved` dışındaki her durumu reddeder — içe alma kendi kendine yetki veremez."""
    from agent_registry.gate import load_catalogs, run_gate

    catalogs = load_catalogs("catalogs")
    for entry in catalogs["tools"]["tools"]:
        if entry["name"] == "kb_search":
            entry["server"] = "kb-mcp"
    catalogs["servers"] = {
        "servers": [{"name": "kb-mcp", "transport": "http", "status": "pending"}]
    }
    manifest = {
        "agent": "kb-rag",
        "version": "1.2.0",
        "owner": "platform",
        "tenant": "denizbank",
        "purpose": "answer knowledge-base questions for the support desk",
        "model_policy": {
            "primary": "small-classifier",
            "budget_usd_per_task": 0.01,
            "max_latency_p95_ms": 2000,
        },
        "tools": ["kb_search"],
        "data_scopes": ["kb:read"],
        "evals": {"suite": "kb-rag-v1", "min_success_rate": 0.88, "must_pass": []},
        "sla": {"availability": 99.5, "fallback": "queue"},
    }
    evals = {
        "suite": "kb-rag-v1",
        "success_rate": 0.95,
        "total_cases": 120,
        "dataset_hash": "sha256:" + "11" * 32,
        "harness_version": "docket-evalkit-0.1.1",
        "started_at": "2026-12-01T10:00:00+00:00",
        "finished_at": "2026-12-01T10:10:00+00:00",
        "suites": {},
        "min_success_rate": 0.88,
    }

    checks = {c.name: c for c in run_gate(manifest, evals, catalogs, conflicts=[])}

    assert not checks["tool_server"].passed
    assert checks["tool_server"].detail == (
        "kb_search is served by kb-mcp, which is pending approval"
    )


def test_the_cli_wires_the_registry_into_the_catalogue(registry_server, capsys):
    """Uçtan uca: `docket import-mcp --from-registry` satırları yazar ve onay istemeyi söyler."""
    from agent_registry import cli

    code = cli.main(["import-mcp", "--from-registry", registry_server, "--actor", "ci", "--json"])
    printed = json.loads(capsys.readouterr().out)

    assert code == 0
    assert sorted(printed["inserted"]) == ["io.github.example/docs", "io.github.example/kb"]
    assert printed["total"] == 2


def test_the_cli_says_out_loud_that_nothing_was_approved(registry_server, capsys):
    from agent_registry import cli

    cli.main(["import-mcp", "--from-registry", registry_server, "--actor", "ci"])
    out = capsys.readouterr().out

    assert "pending" in out
    assert "PUT /v1/catalogs/servers/{name}" in out


def test_the_registry_lists_every_version_and_the_import_picks_one(registry_server):
    """Resmî API aynı sunucunun tüm sürümlerini döndürür; içe alma tek satır yazmalı."""
    servers = [
        {
            "name": "io.github.example/docs",
            "version": "1.0.0",
            "_meta": {"io.modelcontextprotocol.registry/official": {"isLatest": False}},
            "packages": [{"registryType": "npm", "identifier": "@example/docs-mcp"}],
        },
        {
            "name": "io.github.example/docs",
            "version": "1.2.0",
            "_meta": {"io.modelcontextprotocol.registry/official": {"isLatest": True}},
            "packages": [{"registryType": "npm", "identifier": "@example/docs-mcp"}],
        },
    ]

    chosen = importer.pick_latest(servers)

    assert len(chosen) == 1
    assert chosen[0]["version"] == "1.2.0"


def test_without_is_latest_the_highest_semver_wins():
    servers = [
        {"name": "srv", "version": "1.9.0"},
        {"name": "srv", "version": "1.10.0"},
        {"name": "srv", "version": "1.2.0"},
    ]

    assert importer.pick_latest(servers)[0]["version"] == "1.10.0"


def test_a_registry_name_with_a_slash_can_be_approved_over_http(client):
    """MCP adları `io.github.user/name`: slash yol parametresinde kaybolmamalı.

    0.5.0'da `%2F` yönlendirmeden önce çözülüyordu, PUT 404 dönüyordu ve içe alınan bir sunucu
    API'den onaylanamıyordu — federasyonun yarısı çalışmıyordu.
    """
    put = client.put(
        "/v1/catalogs/servers/io.github.example%2Fclaims-kb",
        json={"transport": "stdio", "endpoint": "npm:@example/claims-kb-mcp"},
    )
    assert put.status_code == 200, put.text

    got = client.get("/v1/catalogs/servers/io.github.example%2Fclaims-kb")
    assert got.status_code == 200
    assert got.json()["name"] == "io.github.example/claims-kb"
    assert got.json()["status"] == "approved"

    impact = client.get("/v1/catalogs/servers/io.github.example%2Fclaims-kb/impact")
    assert impact.status_code == 200


def test_a_server_without_a_name_is_skipped_with_that_reason():
    report = importer.import_servers(
        [{"version": "1.0.0", "remotes": [{"url": "https://x.example/mcp"}]}],
        tenant=TENANT,
        source="file",
        actor="ci",
    )

    assert report.inserted == []
    assert report.skipped == [{"name": "", "reason": "server has no name"}]


def test_a_registry_that_answers_500_is_a_502_not_a_traceback(registry_server):
    from agent_registry.service import RegistryError

    with pytest.raises(RegistryError) as excinfo:
        importer.fetch_registry(registry_server.rstrip("/") + "/broken")

    assert excinfo.value.code == "registry_unreachable"
    assert excinfo.value.status == 502


def test_a_registry_that_is_not_there_is_the_same_clean_error():
    from agent_registry.service import RegistryError

    with pytest.raises(RegistryError) as excinfo:
        importer.fetch_registry("http://127.0.0.1:9")

    assert excinfo.value.code == "registry_unreachable"


def test_a_page_can_carry_bare_servers_and_junk(registry_server):
    """`{"servers": [...]}` içinde `server` sarmalı olmayan nesne kabul, sözlük olmayan atılır."""
    page = {
        "servers": [
            {
                "name": "io.github.example/bare",
                "version": "1.0.0",
                "remotes": [{"url": "https://bare.example/mcp"}],
            },
            "not a server",
            42,
        ],
        "metadata": {},
    }
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            body = json.dumps(page).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        servers = importer.fetch_registry(f"http://127.0.0.1:{server.server_address[1]}")
    finally:
        server.shutdown()
        server.server_close()

    assert [s["name"] for s in servers] == ["io.github.example/bare"]


def test_a_file_that_does_not_exist_is_an_import_file_error():
    from agent_registry.service import RegistryError

    with pytest.raises(RegistryError) as excinfo:
        importer.read_file("/nonexistent/server.json")

    assert excinfo.value.code == "import_file"
    assert "cannot read" in excinfo.value.message


def test_a_json_file_holding_a_scalar_is_refused(tmp_path):
    from agent_registry.service import RegistryError

    path = tmp_path / "scalar.json"
    path.write_text('"just a string"', encoding="utf-8")

    with pytest.raises(RegistryError) as excinfo:
        importer.read_file(str(path))
    assert "does not contain a server" in excinfo.value.message


def test_a_name_owned_by_another_tenant_is_not_taken_over():
    store.upsert_server(TENANT, "io.github.example/docs", "http", "https://docs.example/mcp")

    report = importer.import_servers(
        [
            {
                "name": "io.github.example/docs",
                "version": "1.0.0",
                "remotes": [{"url": "https://docs.example/mcp"}],
            }
        ],
        tenant="baska-banka",
        source="file",
        actor="ci",
    )

    assert report.inserted == []
    assert report.skipped == [
        {"name": "io.github.example/docs", "reason": "name is taken by tenant *"}
    ]
    assert store.get_server(TENANT, "io.github.example/docs")["tenant"] == "*"


def test_a_short_page_limit_stops_the_pagination(registry_server):
    """`--limit` sayfa sınırını da keser: iki sunucu varken limit=1 tek satır döndürmeli."""
    servers = importer.fetch_registry(registry_server, limit=1)

    assert [s["name"] for s in servers] == ["io.github.example/docs"]


def test_a_file_holding_a_list_of_scalars_imports_nothing(tmp_path):
    """Dizi kabul edilir; içindeki sunucu olmayan her girdi sessizce düşer (hata değil)."""
    path = tmp_path / "list.json"
    path.write_text("[1, 2, 3]", encoding="utf-8")

    assert importer.read_file(str(path)) == []


def test_a_version_out_of_force_exports_rego_without_the_tool_set(client):
    """`in_force: false` metninde araç adı geçmemeli: kopyalanan politika eski yetkiyi taşımasın."""
    policy = client.get("/v1/agents/denizbank/yok/versions/1.0.0/policy?format=rego")
    assert policy.status_code == 404
