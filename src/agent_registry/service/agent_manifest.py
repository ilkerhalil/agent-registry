"""Agent Manifest v0.2 ihracı — onaylanmış sürümü standart bir imzalı kayda çevirir.

Neden burada: docket'in verdiği grant kendi sürecinde yaşayan bir belgedir; "bu ajan neyle
onaylandı" sorusunun **dışarıdan doğrulanabilir** bir cevabı yoktu. Agent Manifest v0.2 bunun
biçimini tanımlıyor; bu modül docket'in kaydını o biçime taşır, imzayı referans uygulamayla atar ve
dışarıdaki herkesin `manifest verify` ile kontrol edebileceği bir COSE dosyası üretir.

Dürüstlük sınırı — `profile: "composition-only"`:

- **Bağlanan**: `policy_bundle` (ihraç edilen Cedar metni) ve — katalogda her aracın şeması varsa —
  `tool_manifest`. İkisi de docket'in gerçekten bildiği şeyler.
- **Bağlanmayan**: `system_prompt`, `model_identity`, `rag_corpus`, `memory_baseline`,
  `decision_trace`, `delegation_chain`, `supply_chain`, `hitl_record`. Registry bunları görmez;
  uydurmak, imzalı bir yalana imza atmak olurdu. Spec bu durumu tam olarak bu profil için tanımlıyor
  ve doğrulayıcı `INCOMPLETE` döner — imza yine geçerlidir.

Spec'in istediği imza COSE_Sign1 + Ed25519; kendi kripto zarflarımızı yazmak yerine referans
uygulamayı (`agent-manifest`, Apache-2.0) kullanıyoruz, böylece ürettiğimiz dosya onların kendi
doğrulayıcısıyla da geçer.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .. import store
from .common import RegistryError
from .policy_export import policy_for

# Spec §3.1 artifact-to-field tablosu: composition-only ihracında *bağlanmayan* her şey adıyla
# bildirilmek zorunda. Sıra sabit: aynı girdi aynı listeyi üretsin.
ARTIFACTS = (
    "system_prompt",
    "policy_bundle",
    "tool_manifest",
    "model_identity",
    "rag_corpus",
    "memory_baseline",
    "decision_trace",
    "delegation_chain",
    "supply_chain",
    "hitl_record",
)


def library():
    """Referans uygulamayı getirir; yoksa ne yapılacağını söyleyen bir hata verir."""
    try:
        import agent_manifest
    except ModuleNotFoundError as exc:  # pragma: no cover - kurulum hatası
        raise RegistryError(
            "agent-manifest is not installed: uv pip install 'docket-server[agentmanifest]'",
            status=503,
            code="agent_manifest_unavailable",
        ) from exc
    return agent_manifest


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _hash_text(text: str) -> str:
    return "sha256:" + _sha256_hex(text.encode("utf-8"))


def _spiffe_segment(value: str) -> str:
    """SPIFFE yol parçası: harf, rakam, nokta, tire, altçizgi. Gerisi `-` olur."""
    cleaned = "".join(ch if ch.isalnum() or ch in "._-" else "-" for ch in value)
    return cleaned.strip("-") or "unknown"


def uuid7() -> str:
    """RFC 9562 UUID v7; spec sürüm nibble'ının 7 olmasını şart koşuyor."""
    stamp = int(datetime.now(UTC).timestamp() * 1000) & ((1 << 48) - 1)
    rand = secrets.randbits(62)
    value = (stamp << 80) | (0x7 << 76) | (rand & ((0xF << 72) - 1))
    value = (value & ~(0b11 << 62)) | (0b10 << 62)
    return str(uuid.UUID(int=value))


@dataclass(frozen=True)
class Key:
    """İmza anahtarı: 32 baytlık Ed25519 tohumu, hex olarak dosyada."""

    path: Path
    private_hex: str

    def keypair(self):  # noqa: ANN201 - kütüphane tipi opsiyonel bağımlılıkta
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ed25519

        lib = library()
        private = ed25519.Ed25519PrivateKey.from_private_bytes(bytes.fromhex(self.private_hex))
        public = private.public_key()
        raw = public.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        return lib.Ed25519KeyPair(private, ed25519.Ed25519PublicKey.from_public_bytes(raw))


def generate_key(path: Path) -> dict[str, str]:
    """Yeni anahtar üretir, dosyaya 0600 ile yazar ve açık anahtarı döndürür."""
    lib = library()
    keypair = lib.generate_ed25519()
    from cryptography.hazmat.primitives import serialization

    seed = keypair.private_key.private_bytes(
        serialization.Encoding.Raw,
        serialization.PrivateFormat.Raw,
        serialization.NoEncryption(),
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(seed.hex(), encoding="utf-8")
    path.chmod(0o600)
    return {
        "path": str(path),
        "public_key": keypair.public_b64url(),
        "key_id": str(keypair.key_id),
    }


def load_key(path: str | Path | None) -> Key:
    if not path:
        raise RegistryError(
            "no signing key: set AGENT_MANIFEST_KEY or run `docket keygen --out <path>`",
            status=503,
            code="agent_manifest_key_missing",
        )
    file = Path(path)
    if not file.is_file():
        raise RegistryError(
            f"agent manifest key not found: {file}",
            status=503,
            code="agent_manifest_key_missing",
        )
    private_hex = file.read_text(encoding="utf-8").strip()
    if len(private_hex) != 64:
        raise RegistryError(
            "agent manifest key must be 64 hex characters "
            f"(32-byte Ed25519 seed), got {len(private_hex)}",
            status=503,
            code="agent_manifest_key_invalid",
        )
    return Key(path=file, private_hex=private_hex)


def _tools_artifact(
    tenant: str, manifest: dict[str, Any], version: str, trust_domain: str
) -> dict | None:
    """Her aracın şeması katalogda varsa `tool_manifest`ı bağlar.

    Yoksa `None` döner ve çağıran onu `unbound_artifacts`a yazar: olmayan şemayı uydurmak,
    imzalı belgeye yanlış bilgi koymak olurdu.
    """
    names = sorted(manifest.get("tools") or [])
    if not names:
        return None
    entries = []
    for name in names:
        tool = store.get_tool(tenant, name)
        if not tool or not tool.get("schema_hash"):
            # Şeması olmayan aracın "şemasını" uydurmak, imzalı belgeye yanlış bilgi koymak olur.
            return None
        entries.append(
            {
                "tool_id": f"co.docket.{_spiffe_segment(name)}",
                "tool_name": name,
                "endpoint_id": (
                    f"spiffe://{trust_domain}/mcp/"
                    f"{_spiffe_segment(tool.get('server') or 'catalog')}/prod"
                ),
                "schema_hash": tool["schema_hash"]
                if str(tool["schema_hash"]).startswith("sha256:")
                else f"sha256:{tool['schema_hash']}",
                "description_hash": _hash_text(tool.get("description") or name),
                "version": version,
                "egress_destinations": [],
            }
        )
    lib = library()
    typed = [lib.ToolEntry(**entry) for entry in entries]
    from agent_manifest._merkle import build_catalog_tree

    return {
        "catalog_hash": build_catalog_tree(typed),
        "tools": entries,
        "allow_dynamic_registration": False,
        "rug_pull_policy": "deny-and-alert",
        "bound_at": _stamp(datetime.now(UTC)),
    }


def _stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def build(
    tenant: str,
    agent: str,
    version: str,
    *,
    env: str = "prod",
    region: str | None = None,
    key_path: str | Path | None,
    trust_domain: str = "docket.local",
    ttl_days: int = 90,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Onaylanmış sürümü Agent Manifest v0.2 olarak imzalar.

    Sürüm yürürlükte değilse ihraç edilmez (409): imzalı bir belge, "hâlâ geçerli" diye okunur.
    """
    moment = (now or datetime.now(UTC)).astimezone(UTC).replace(microsecond=0)
    record = store.get_agent(tenant, agent)
    if record is None:
        raise RegistryError(f"agent {agent!r} is not registered", status=404, code="unknown_agent")
    row = store.get_version(record["id"], version)
    if row is None:
        raise RegistryError(
            f"version {version!r} of {agent} is not registered", status=404, code="unknown_version"
        )
    deployment = store.get_active_deployment(record["id"], env, region)
    if row["state"] != "active" or deployment is None:
        reason = (
            f"version state is {row['state']!r}"
            if row["state"] != "active"
            else f"no active deployment in {env}"
        )
        raise RegistryError(
            f"{agent}@{version} is not in force — {reason}; "
            "an exported manifest would outlive the grant",
            status=409,
            code="version_not_in_force",
        )

    manifest = row["manifest_json"] or {}
    policy = policy_for(tenant, agent, version, env=env, fmt="cedar", region=region)
    artifacts: dict[str, Any] = {
        "policy_bundle": {
            "hash": policy["policy_hash"],
            "policy_language": "cedar",
            "version": version,
            "enforcement_mode": "enforce",
            "bound_at": _stamp(moment),
        }
    }
    tool_manifest = _tools_artifact(tenant, manifest, version, trust_domain)
    if tool_manifest is not None:
        artifacts["tool_manifest"] = tool_manifest

    unbound = [name for name in ARTIFACTS if name not in artifacts]
    payload: dict[str, Any] = {
        "@context": "https://manifest.agentrust-io.com/v0.2/context.json",
        "@type": "AgentManifest",
        "manifest_id": uuid7(),
        "agent_id": (
            f"spiffe://{trust_domain}/agent/{_spiffe_segment(tenant)}/"
            f"{_spiffe_segment(agent)}/{_spiffe_segment(version)}"
        ),
        "version": "0.2",
        "issued_at": _stamp(moment),
        "expires_at": _stamp(moment + timedelta(days=ttl_days)),
        "issuer": f"spiffe://{trust_domain}/signing-authority",
        "crypto_profile": "standard",
        "profile": "composition-only",
        "unbound_artifacts": unbound,
        "artifacts": artifacts,
    }

    lib = library()
    key = load_key(key_path)
    keypair = key.keypair()
    cose = lib.sign_cose_sign1(payload, keypair)
    verification = lib.verify_cose_manifest(cose, {str(keypair.key_id): keypair.public_b64url()})
    if not verification.verified:  # pragma: no cover - imza attıysak doğrulamalı
        raise RegistryError(
            "the manifest did not verify with the key that signed it",
            status=500,
            code="agent_manifest_invalid",
        )

    return {
        "manifest": payload,
        "cose": cose,
        "cose_b64": base64.b64encode(cose).decode("ascii"),
        "manifest_id": payload["manifest_id"],
        "agent_id": payload["agent_id"],
        "manifest_hash": verification.manifest_hash,
        "profile": payload["profile"],
        "unbound_artifacts": unbound,
        "key_id": str(keypair.key_id),
        "public_key": keypair.public_b64url(),
        "media_type": 'application/cose; cose-type="cose-sign1"',
    }


def verify(cose: bytes, public_key: str) -> dict[str, Any]:
    """İhraç edilen dosyayı verilen açık anahtarla doğrular (base64url ya da hex kabul)."""
    lib = library()
    value = public_key.strip()
    if len(value) == 64 and all(ch in "0123456789abcdef" for ch in value.lower()):
        raw = bytes.fromhex(value)
        value = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    try:
        verification = lib.verify_cose_manifest(cose, {_key_id_for(value): value})
    except Exception as exc:  # noqa: BLE001 - kütüphane hataları tek biçime çevrilir
        raise RegistryError(
            f"cannot verify: {exc}", status=422, code="agent_manifest_unverifiable"
        ) from exc
    return {
        "verified": bool(verification.verified),
        "manifest_hash": verification.manifest_hash,
        "manifest_id": (verification.manifest or {}).get("manifest_id"),
        "agent_id": (verification.manifest or {}).get("agent_id"),
        "profile": (verification.manifest or {}).get("profile"),
        "artifacts": sorted((verification.manifest or {}).get("artifacts") or {}),
        "unbound_artifacts": (verification.manifest or {}).get("unbound_artifacts") or [],
    }


def _key_id_for(public_b64url: str) -> str:
    """key_id = SHA-256(public key raw bytes); spec'in COSE kid kuralı."""
    padding = "=" * (-len(public_b64url) % 4)
    raw = base64.urlsafe_b64decode(public_b64url + padding)
    return _sha256_hex(raw)


def record_export(
    *,
    tenant: str,
    agent: str,
    version: str,
    result: dict[str, Any],
    actor: str,
) -> dict[str, Any]:
    """İhracı kayda geçirir: dosya kimsenin elinde kalmasa da neyin imzalandığı bilinsin."""
    return store.insert_agent_manifest(
        tenant=tenant,
        agent=agent,
        version=version,
        manifest_id=result["manifest_id"],
        manifest_hash=result["manifest_hash"],
        key_id=result["key_id"],
        payload=result["manifest"],
        cose=result["cose"],
        actor=actor,
    )


def as_json(result: dict[str, Any]) -> dict[str, Any]:
    """HTTP yanıtı: COSE base64 olarak, çözülmüş belge yanında."""
    return {key: value for key, value in result.items() if key != "cose"}


__all__ = [
    "ARTIFACTS",
    "build",
    "generate_key",
    "library",
    "load_key",
    "record_export",
    "uuid7",
    "verify",
    "as_json",
]
