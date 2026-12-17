"""Katalog federasyonu: MCP Registry API'si ya da bir `server.json` dosyası → `mcp_server` satırı.

İki kural bu modülün tamamını açıklar:

1. **İçe alma onay değildir.** Gelen her satır `pending` doğar; `status`'ü yalnız `PUT
   /v1/catalogs/servers/{name}` değiştirir. Kapı `approved` dışındaki her durumu reddeder, yani
   federasyon kendi kendine yetki dağıtamaz.
2. **Yeniden içe alma geri alma kararını ezmez.** `revoked` bir sunucu içe alındığında `revoked`
   kalır: iptal, "kaynağı kayboldu" ile aynı şey değildir.
"""

from __future__ import annotations

import hashlib
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from .. import store
from .common import RegistryError

REGISTRY_API_PATH = "/v0/servers"


@dataclass
class ImportReport:
    inserted: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)
    approved_untouched: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "inserted": self.inserted,
            "updated": self.updated,
            "unchanged": self.unchanged,
            "skipped": self.skipped,
            "approved_untouched": self.approved_untouched,
            "total": len(self.inserted) + len(self.updated) + len(self.unchanged),
        }


def fingerprint_of(server: dict) -> str:
    """`server.json`'ın kanonik biçiminin özeti — onayın hangi metne verildiğini sabitler."""
    canonical = json.dumps(server, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def describe(server: dict) -> dict:
    """`server.json` → `(name, transport, endpoint)`; taşıması okunamayan sunucu atlanır."""
    name = (server.get("name") or "").strip()
    if not name:
        return {"name": "", "reason": "server has no name"}

    remotes = server.get("remotes") or []
    if remotes:
        url = (remotes[0] or {}).get("url") or (remotes[0] or {}).get("endpoint")
        if url:
            return {"name": name, "transport": "http", "endpoint": str(url)}

    packages = server.get("packages") or []
    for package in packages:
        kind = (package or {}).get("registryType") or (package or {}).get("registry_type")
        identifier = (package or {}).get("identifier") or (package or {}).get("name")
        if kind and identifier:
            return {"name": name, "transport": "stdio", "endpoint": f"{kind}:{identifier}"}

    return {"name": name, "reason": "no remote URL and no package to run"}


def _get_json(url: str, timeout: float = 20.0) -> dict:
    request = urllib.request.Request(url, headers={"accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RegistryError(
            f"registry answered {exc.code} for {url}", status=502, code="registry_unreachable"
        ) from exc
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise RegistryError(
            f"could not read {url}: {exc}", status=502, code="registry_unreachable"
        ) from exc


def fetch_registry(base_url: str, *, limit: int = 200) -> list[dict]:
    """Resmî MCP Registry API'sini sayfa sayfa okur (`metadata.nextCursor`)."""
    base = base_url.rstrip("/")
    servers: list[dict] = []
    cursor: str | None = None
    while len(servers) < limit:
        url = f"{base}{REGISTRY_API_PATH}?limit=100"
        if cursor:
            url += f"&cursor={urllib.parse.quote(cursor)}"
        payload = _get_json(url)
        for entry in payload.get("servers") or []:
            server = entry.get("server") if isinstance(entry, dict) else None
            if isinstance(server, dict):
                # Resmî API her sunucunun *tüm sürümlerini* listeler ve hangisinin güncel
                # olduğunu `_meta`da söyler; bu bilgi kaybolursa aynı ad birden çok kez yazılır.
                servers.append({**server, "_meta": entry.get("_meta") or {}})
            elif isinstance(entry, dict):
                # Sarmalsız sunucu nesnesi de kabul: bazı API'ler `server` anahtarını atar.
                servers.append(entry)
            # Geri kalan her şey sunucu değil; sessizce atlanır (describe() bunu zaten söylerdi,
            # ama sözlük olmayan bir girdi oraya hiç ulaşmamalı).
            if len(servers) >= limit:
                break
        cursor = (payload.get("metadata") or {}).get("nextCursor")
        if not cursor:
            break
    return servers


def _only_dicts(entries: list) -> list[dict]:
    """`server` sarmalını açar; sözlük olmayan girdiyi atar (sunucu değil)."""
    out: list[dict] = []
    for entry in entries:
        server = entry.get("server") if isinstance(entry, dict) and "server" in entry else entry
        if isinstance(server, dict):
            out.append(server)
    return out


def read_file(path: str) -> list[dict]:
    """Tek bir `server.json`, bir dizi ya da `{"servers": [...]}` kabul eder."""
    try:
        with open(path, encoding="utf-8") as handle:
            payload = json.load(handle)
    except OSError as exc:
        raise RegistryError(f"cannot read {path}: {exc}", status=400, code="import_file") from exc
    except json.JSONDecodeError as exc:
        raise RegistryError(
            f"{path} is not valid JSON: {exc}", status=400, code="import_file"
        ) from exc

    if isinstance(payload, list):
        return _only_dicts(payload)
    if isinstance(payload, dict) and isinstance(payload.get("servers"), list):
        return _only_dicts(payload["servers"])
    if isinstance(payload, dict):
        return [payload]
    raise RegistryError(f"{path} does not contain a server", status=400, code="import_file")


def _is_latest(server: dict) -> bool:
    official = (server.get("_meta") or {}).get("io.modelcontextprotocol.registry/official") or {}
    return bool(official.get("isLatest"))


def _version_key(server: dict) -> tuple:
    """`1.10.0` > `1.9.0`: sürümü sayı sayı karşılaştır, `isLatest` yoksa en yeniyi seç."""
    parts = re.split(r"[.+-]", str(server.get("version") or "0"))
    return tuple(int(part) if part.isdigit() else 0 for part in parts)


def pick_latest(servers: list[dict]) -> list[dict]:
    """Aynı adın birden çok sürümü gelirse birini seç: `isLatest`, yoksa en yüksek sürüm."""
    chosen: dict[str, dict] = {}
    for server in servers:
        name = str(server.get("name") or "")
        current = chosen.get(name)
        if current is None:
            chosen[name] = server
        elif _is_latest(server) and not _is_latest(current):
            chosen[name] = server
        elif _is_latest(server) == _is_latest(current) and _version_key(server) > _version_key(
            current
        ):
            chosen[name] = server
    return list(chosen.values())


def import_servers(
    servers: list[dict],
    *,
    tenant: str,
    source: str,
    source_url: str | None = None,
    actor: str,
    dry_run: bool = False,
) -> ImportReport:
    report = ImportReport()
    for server in pick_latest(servers):
        described = describe(server)
        name = described.get("name") or ""
        if described.get("reason"):
            report.skipped.append({"name": name, "reason": described["reason"]})
            continue
        fingerprint = fingerprint_of(server)
        existing = store.get_server(tenant, name)
        if existing and existing["tenant"] != tenant:
            report.skipped.append(
                {"name": name, "reason": f"name is taken by tenant {existing['tenant']}"}
            )
            continue
        same_shape = (
            existing is not None
            and existing["fingerprint"] == fingerprint
            and existing["transport"] == described["transport"]
            and existing["endpoint"] == described["endpoint"]
        )
        if same_shape:
            report.unchanged.append(name)
            continue
        if existing and existing["status"] == "approved":
            # Onaylı sunucunun parmak izi değişti: kararı insan yeniden vermeli, içe alma sessizce
            # güncellememeli. Kayıt güncellenir, onay yerinde kalır, fark raporda görünür.
            report.approved_untouched.append(name)
        if dry_run:
            (report.updated if existing else report.inserted).append(name)
            continue
        store.upsert_imported_server(
            tenant,
            name,
            described["transport"],
            described["endpoint"],
            fingerprint=fingerprint,
            source=source,
            source_url=source_url,
        )
        (report.updated if existing else report.inserted).append(name)

    if not dry_run:
        store.insert_audit(
            actor=actor,
            action="catalog.server.import",
            object_type="mcp_server",
            object_id=f"{tenant}/*",
            detail={
                "source": source,
                "source_url": source_url,
                "inserted": len(report.inserted),
                "updated": len(report.updated),
                "unchanged": len(report.unchanged),
                "skipped": len(report.skipped),
            },
        )
    return report
