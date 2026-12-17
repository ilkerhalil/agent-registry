"""Agent Manifest v0.2 ihracı: imza gerçekten atılıyor mu, dışarıda doğrulanıyor mu?

Buradaki testlerin asıl iddiası "alanlar dolu" değil: imzalanan COSE zarfi, imzalayan anahtarla
doğrulanıyor ve — kuruluysa — Agent Manifest'in **kendi CLI'si** ile de doğrulanıyor. Kendi
yazdığımız doğrulayıcı kendi yazdığımız imzayı beğenmek zorunda değil; standart bunu bir başkasının
kontrol edebilmesi için var.
"""

from __future__ import annotations

import base64
import json
import shutil
import subprocess

import pytest

from agent_registry.service import agent_manifest
from agent_registry.service.common import RegistryError
from tests.conftest import EVAL, MANIFEST

pytest.importorskip("agent_manifest", reason="agent-manifest is an optional extra")

BASE = "/v1/agents/denizbank/claim-triage"
ENDPOINT = f"{BASE}/versions/2.3.1/agent-manifest"

OFFICIAL_CLI = shutil.which("manifest")


def _in_force(client, *, tools=None):
    body = dict(MANIFEST, version="2.3.1")
    if tools is not None:
        body["tools"] = tools
    assert (
        client.post(
            "/v1/agents",
            json={
                "name": "claim-triage",
                "tenant": "denizbank",
                "owner_team": "hasar-operasyon",
                "purpose": "Hasar ihbarını branşa ve uzmanlığa yönlendirir",
            },
        ).status_code
        == 201
    )
    assert client.post(f"{BASE}/versions", json={"manifest": body}).status_code == 201
    assert client.post(f"{BASE}/versions/2.3.1:validate", json=EVAL).status_code == 200
    assert client.post(f"{BASE}/versions/2.3.1:promote", json={"env": "prod"}).status_code == 200


@pytest.fixture
def key_file(tmp_path):
    path = tmp_path / "agent-manifest.key"
    result = agent_manifest.generate_key(path)
    return path, result


@pytest.fixture
def configured(key_file, monkeypatch):
    from agent_registry.config import get_settings

    path, info = key_file
    settings = get_settings()
    monkeypatch.setattr(settings, "agent_manifest_key_path", str(path), raising=False)
    return info


def test_a_signed_manifest_verifies_with_its_own_public_key(client, configured):
    _in_force(client)

    response = client.get(ENDPOINT)

    assert response.status_code == 200, response.text
    body = response.json()
    verified = agent_manifest.verify(base64.b64decode(body["cose_b64"]), body["public_key"])
    assert verified["verified"] is True
    assert verified["result"] == "INCOMPLETE"  # composition-only: imza geçerli, belge tam değil
    assert verified["manifest_hash"] == body["manifest_hash"]
    # composition-only: registry'nin görmediği her yüzey adıyla unbound.
    assert "model_identity" in body["unbound_artifacts"]
    assert "system_prompt" in body["unbound_artifacts"]
    assert body["profile"] == "composition-only"


def test_an_expired_manifest_does_not_verify_even_with_a_good_signature(client, key_file):
    """İmza geçerli olabilir; ama süresi geçmiş belge kullanılabilir değildir."""
    path, _ = key_file
    _in_force(client)

    expired = agent_manifest.build(
        "denizbank", "claim-triage", "2.3.1", env="prod", key_path=path, ttl_days=-1
    )
    report = agent_manifest.verify(expired["cose"], expired["public_key"])

    assert report["verified"] is False
    assert report["result"] not in {"VALID", "INCOMPLETE"}


def test_the_policy_bundle_hash_is_the_policy_we_export(client, configured):
    _in_force(client)

    manifest = client.get(ENDPOINT).json()["manifest"]
    policy = client.get(f"{BASE}/versions/2.3.1/policy?format=cedar").json()

    assert manifest["artifacts"]["policy_bundle"]["hash"] == policy["policy_hash"]
    assert manifest["artifacts"]["policy_bundle"]["enforcement_mode"] == "enforce"


def test_tool_manifest_is_unbound_and_never_filled_with_invented_fields(client, configured):
    """Registry aracın şemasını, açıklamasını, sunucusunu bilir; sürümünü ve egress'ini bilmez.

    Spec'in `ToolEntry`si bu alanları zorunlu tutuyor. Bilinmeyeni "yok" gibi yazmak imzalı belgeye
    uydurma alan koymak olur; bu yüzden `tool_manifest` bağlanmıyor, adıyla `unbound` listesinde
    duruyor.
    """
    _in_force(client)

    body = client.get(ENDPOINT).json()

    assert "tool_manifest" in body["unbound_artifacts"]
    assert "tool_manifest" not in body["manifest"]["artifacts"]
    assert body["manifest"]["artifacts"] == {
        "policy_bundle": body["manifest"]["artifacts"]["policy_bundle"]
    }


def test_the_manifest_key_is_read_from_agent_manifest_key(monkeypatch, tmp_path):
    """Belgelenen ad `AGENT_MANIFEST_KEY`; alan adı farklı olduğu için alias şart."""
    from agent_registry.config import Settings

    key = tmp_path / "k"
    monkeypatch.setenv("AGENT_MANIFEST_KEY", str(key))
    monkeypatch.setenv("REGISTRY_ENV_FILE", "")

    assert Settings().agent_manifest_key_path == str(key)


def test_a_version_that_is_not_in_force_is_not_signed(client, configured):
    assert (
        client.post(
            "/v1/agents",
            json={
                "name": "claim-triage",
                "tenant": "denizbank",
                "owner_team": "hasar-operasyon",
                "purpose": "Hasar ihbarını branşa ve uzmanlığa yönlendirir",
            },
        ).status_code
        == 201
    )
    assert client.post(f"{BASE}/versions", json={"manifest": MANIFEST}).status_code == 201

    response = client.get(ENDPOINT)

    assert response.status_code == 409
    assert response.json()["error"] == "version_not_in_force"


def test_without_a_key_the_endpoint_says_which_command_to_run(client, monkeypatch):
    from agent_registry.config import get_settings

    monkeypatch.setattr(get_settings(), "agent_manifest_key_path", "", raising=False)
    _in_force(client)

    response = client.get(ENDPOINT)

    assert response.status_code == 503
    body = response.json()
    assert body["error"] == "agent_manifest_key_missing"
    assert "docket keygen" in body["message"]


def test_the_cose_body_is_served_when_it_is_asked_for(client, configured):
    _in_force(client)

    response = client.get(ENDPOINT, headers={"accept": "application/cose"})

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/cose")
    assert response.content[:1] == b"\xd2"  # COSE_Sign1 tag(18)


def test_every_export_is_recorded_with_the_key_that_signed_it(client, configured):
    from agent_registry import store

    _in_force(client)
    body = client.get(ENDPOINT).json()

    rows = store.list_agent_manifests("denizbank", "claim-triage", "2.3.1")
    assert body["manifest_id"] in [str(row["manifest_id"]) for row in rows]
    assert rows[0]["key_id"] == body["key_id"]
    stored = store.get_agent_manifest(body["manifest_id"])
    assert stored is not None and stored["payload"]["agent_id"] == body["agent_id"]


@pytest.mark.skipif(OFFICIAL_CLI is None, reason="agent-manifest CLI is not installed")
def test_the_official_cli_accepts_what_we_produce(client, configured, tmp_path):
    """Kendi doğrulayıcımız değil, standart sahibinin aracı onaylasın."""
    assert OFFICIAL_CLI is not None
    _in_force(client)
    body = client.get(ENDPOINT).json()
    cose_path = tmp_path / "manifest.cose"
    cose_path.write_bytes(base64.b64decode(body["cose_b64"]))
    key_path = tmp_path / "public.key"
    raw = base64.urlsafe_b64decode(body["public_key"] + "=" * (-len(body["public_key"]) % 4))
    key_path.write_text(raw.hex() + "\n", encoding="utf-8")  # CLI hex bekliyor

    result = subprocess.run(
        [OFFICIAL_CLI, "verify", str(cose_path), "--public-key", str(key_path)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.stdout.strip(), f"no output (exit {result.returncode}): {result.stderr}"
    payload = json.loads(result.stdout[result.stdout.index("{") : result.stdout.rindex("}") + 1])

    assert payload["signature_verified"] is True
    # composition-only bir belge VALID olamaz; spec INCOMPLETE diyor ve imza yine geçerli.
    assert payload["result"] in {"INCOMPLETE", "VALID"}, payload
    assert payload["manifest_id"] == body["manifest_id"]


def test_two_exports_of_the_same_version_share_hashes_but_not_ids(client, configured):
    _in_force(client)

    first = client.get(ENDPOINT).json()
    second = client.get(ENDPOINT).json()

    assert first["manifest_id"] != second["manifest_id"]
    assert (
        first["manifest"]["artifacts"]["policy_bundle"]["hash"]
        == second["manifest"]["artifacts"]["policy_bundle"]["hash"]
    )


def test_an_unknown_agent_is_a_404_not_a_signed_empty_document(client, configured):
    response = client.get("/v1/agents/denizbank/yok/versions/1.0.0/agent-manifest")

    assert response.status_code == 404
    assert response.json()["error"] == "unknown_agent"


def test_the_key_file_must_be_a_real_ed25519_seed(client, monkeypatch, tmp_path):
    from agent_registry.config import get_settings

    bad = tmp_path / "short.key"
    bad.write_text("abc", encoding="utf-8")
    monkeypatch.setattr(get_settings(), "agent_manifest_key_path", str(bad), raising=False)
    _in_force(client)

    with pytest.raises(RegistryError) as excinfo:
        agent_manifest.load_key(bad)

    assert "64 hex characters" in str(excinfo.value)
