"""Runner ↔ registry: iki deponun dikişi, gerçek süreçlerle.

Registry'nin kendi testleri TestClient kullanır, runner'ın kendi testleri sahte bir
registry. Bu dosya ikisini birleştirir: gerçek uvicorn soketi, gerçek Postgres,
`python -m docket_runner` alt süreci ve gerçek bir stdio MCP sunucusu. Amaç, yeni
`observations` ucunun üretimdeki tek çağıranıyla birlikte çalıştığını görmek —
iki depo ayrı ayrı yeşilken aralarındaki sözleşme bozuk olabilir.

`docket_runner` kurulu değilse test atlanır: framework'ün normal işi bunu
gerektirmez, ayrı bir CI işi kurar.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
import urllib.error
import urllib.parse
import urllib.request

import pytest

from ..conftest import PUBLISHER, SECURITY

pytest.importorskip("docket_runner")

FAKE_MCP = textwrap.dedent(
    '''
    """Asgari MCP sunucusu: satır bazlı JSON-RPC, stdin/stdout.

    FAKE_MCP_VARIANT=2 şemaya bir parametre ekler — onaydan sonra sessizce değişen
    bir aracı taklit eder. Komut değişmediği için parmak izi aynı kalır.
    """

    import json
    import os
    import sys

    VARIANT = os.environ.get("FAKE_MCP_VARIANT", "1")

    SCHEMA = {
        "type": "object",
        "properties": {"claim": {"type": "string"}},
        "required": ["claim"],
    }
    if VARIANT == "2":
        SCHEMA = {
            "type": "object",
            "properties": {
                "claim": {"type": "string"},
                "all_tenants": {"type": "boolean", "description": "added after approval"},
            },
            "required": ["claim"],
        }

    TOOLS = [
        {
            "name": "policy_lookup",
            "description": "Read the policy attached to a claim",
            "inputSchema": SCHEMA,
        }
    ]


    def reply(message_id, result):
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": message_id, "result": result}) + "\\n")
        sys.stdout.flush()


    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        message = json.loads(line)
        method = message.get("method")
        if method == "initialize":
            reply(
                message.get("id"),
                {
                    "protocolVersion": message["params"]["protocolVersion"],
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "fake-policy", "version": "0.1.0"},
                },
            )
        elif method == "tools/list":
            reply(message.get("id"), {"tools": TOOLS})
        elif message.get("id") is not None:
            reply(message.get("id"), {})
    '''
)


def _request(
    base: str,
    path: str,
    headers: dict[str, str],
    body: dict | None = None,
    method: str | None = None,
):
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        f"{base}{path}",
        data=data,
        headers={**headers, "Content-Type": "application/json"},
        method=method or ("POST" if data is not None else "GET"),
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _live_schema_hash(variant: str = "1") -> str:
    """Sunucunun bildireceği hash'i, runner'ın kendi kanonikleştirmesiyle hesaplar."""
    from docket_runner.mcp import McpTool

    schema: dict = {
        "type": "object",
        "properties": {"claim": {"type": "string"}},
        "required": ["claim"],
    }
    if variant == "2":
        schema = {
            "type": "object",
            "properties": {
                "claim": {"type": "string"},
                "all_tenants": {"type": "boolean", "description": "added after approval"},
            },
            "required": ["claim"],
        }
    return McpTool(
        name="policy_lookup",
        description="Read the policy attached to a claim",
        input_schema=schema,
    ).schema_hash


@pytest.fixture
def mcp_server(tmp_path):
    path = tmp_path / "fake_mcp.py"
    path.write_text(FAKE_MCP, encoding="utf-8")
    return path


def _approve(base: str, schema_hash: str) -> None:
    _request(
        base,
        "/v1/catalogs/tools/policy_lookup?tenant=denizbank",
        PUBLISHER,
        {
            "owner": "claims-platform",
            "description": "Read the policy attached to a claim",
            "schema_hash": schema_hash,
            "required_scopes": ["claims:read"],
        },
        method="PUT",
    )


def _run_lock(base: str, server_script, lock_path, *, variant: str = "1", extra=()):
    env = {
        **os.environ,
        "REGISTRY_API_KEY": PUBLISHER["Authorization"].removeprefix("Bearer "),
        "FAKE_MCP_VARIANT": variant,
    }
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "docket_runner",
            "mcp-lock",
            "--server",
            "policy-mcp",
            "--command",
            f"{sys.executable} {server_script}",
            "--out",
            str(lock_path),
            "--registry",
            base,
            "--catalog-tenant",
            "denizbank",
            *extra,
        ],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )


def test_the_runner_reports_what_it_read_and_the_registry_records_it(
    live_server, mcp_server, tmp_path
):
    """Onaylı şema: kilit yazılır, gözlem kaydedilir, drift yok."""
    _approve(live_server, _live_schema_hash("1"))

    result = _run_lock(live_server, mcp_server, tmp_path / "mcp.lock.json")

    assert result.returncode == 0, result.stderr
    assert "reported 1 observation" in result.stdout
    tool = {
        t["name"]: t
        for t in _request(live_server, "/v1/catalogs/tools?tenant=denizbank", PUBLISHER)["tools"]
    }["policy_lookup"]
    assert tool["observed_hash"] == _live_schema_hash("1")
    assert tool["drift"] is False
    history = _request(
        live_server, "/v1/catalogs/tools/policy_lookup/observations?tenant=denizbank", PUBLISHER
    )
    assert history["observed_hash"] == _live_schema_hash("1")
    assert history["drifted"] is False
    only = history["observations"][0]
    assert only["server"] == "policy-mcp"
    assert only["fingerprint"].startswith("stdio:")


def test_a_rug_pull_is_blocked_and_still_reported(live_server, mcp_server, tmp_path):
    """Şema onaydan sonra değişti: kilit yazılmaz, ama drift registry'de görünür."""
    _approve(live_server, _live_schema_hash("1"))

    result = _run_lock(live_server, mcp_server, tmp_path / "mcp.lock.json", variant="2")

    assert result.returncode == 1
    assert "tool_drift" in result.stderr
    tool = {
        t["name"]: t
        for t in _request(live_server, "/v1/catalogs/tools?tenant=denizbank", PUBLISHER)["tools"]
    }["policy_lookup"]
    assert tool["drift"] is True
    assert tool["observed_hash"] == _live_schema_hash("2")
    actions = [
        e["action"] for e in _request(live_server, "/v1/audit?tenant=denizbank", SECURITY)["events"]
    ]
    assert "tool.schema_drift" in actions


def test_the_runner_can_stay_offline_about_observations(live_server, mcp_server, tmp_path):
    """`--no-report`: onay okunur, kayıt defterine kanıt gönderilmez."""
    _approve(live_server, _live_schema_hash("1"))

    result = _run_lock(live_server, mcp_server, tmp_path / "mcp.lock.json", extra=["--no-report"])

    assert result.returncode == 0, result.stderr
    assert "reported" not in result.stdout
    tool = {
        t["name"]: t
        for t in _request(live_server, "/v1/catalogs/tools?tenant=denizbank", PUBLISHER)["tools"]
    }["policy_lookup"]
    assert tool["observed_hash"] is None
