"""İmzalı denetim arşivi: JSONL dosyası ve yanındaki manifest.

`docket archive-audit` olayları JSONL'e yazar (silmez) ve yanına
`<ad>.manifest.json` koyar: satır sayısı, son `audit_id`, dosyanın sha256 özeti ve o
andaki imzalı şeffaflık kökü (`/v1/transparency/root` yanıtıyla aynı gövde).
`verify_archive` dosyanın özetini, satır sayısını ve kök imzasını yeniden denetler;
arşiv sonradan değişirse doğrulama düşer.

WORM'a teslim operasyoneldir; docket yalnız "bu dosya o gün bu köke kadardı"
kanıtını üretir. Kök bütün defteri kapsar — arşiv defterin tamamıysa
`line_count == root.tree_size` olur; tek satırın kökte olduğunu `/v1/transparency/proof`
söyler.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .transparency import root_payload

FORMAT = "docket-audit-archive/1"


class ArchiveError(Exception):
    """Arşiv ya da manifest tutarsız: doğrulama düşer."""


def manifest_path(jsonl_path: str | Path) -> Path:
    """JSONL'in yanındaki manifest: `audit.jsonl` → `audit.manifest.json`."""
    return Path(jsonl_path).with_suffix(".manifest.json")


def file_digest(path: str | Path) -> str:
    return "sha256:" + hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_manifest(
    jsonl_path: str | Path,
    *,
    before: str,
    row_count: int,
    last_audit_id: int | None,
    root: dict[str, Any],
    created_at: str | None = None,
) -> Path:
    """Manifest'i yazar ve yolunu döner; kök, çağıranın verdiği imzalı köktür."""
    path = Path(jsonl_path)
    manifest = {
        "format": FORMAT,
        "created_at": created_at or datetime.now(UTC).isoformat(),
        "before": before,
        "file": path.name,
        "file_sha256": file_digest(path),
        "line_count": row_count,
        "last_audit_id": last_audit_id,
        "root": {
            "tree_size": root["tree_size"],
            "root_hash": root["root_hash"],
            "signed_at": root["signed_at"],
            "signature": root["signature"],
        },
    }
    target = manifest_path(path)
    target.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return target


def _verify_root_signature(root: dict[str, Any]) -> None:
    from .config import get_settings
    from .signers import SignerError, get_signer

    payload = root_payload(root["tree_size"], root["root_hash"], root["signed_at"])
    try:
        get_signer(get_settings()).verify(payload, root["signature"])
    except SignerError as exc:
        raise ArchiveError(f"root signature does not verify: {exc}") from exc


def verify_archive(
    jsonl_path: str | Path,
    *,
    verify_root_signature: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Manifest'i ve dosyayı denetler; özet döner, tutarsızlıkta ArchiveError."""
    path = Path(jsonl_path)
    target = manifest_path(path)
    if not path.exists():
        raise ArchiveError(f"archive not found: {path}")
    if not target.exists():
        raise ArchiveError(f"manifest not found: {target}")
    try:
        manifest = json.loads(target.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ArchiveError(f"manifest is not valid JSON: {exc}") from exc
    if manifest.get("format") != FORMAT:
        raise ArchiveError(f"unknown archive format: {manifest.get('format')!r}")
    if manifest.get("file") != path.name:
        raise ArchiveError(
            f"manifest names {manifest.get('file')!r}, not {path.name!r}: "
            "wrong file for this manifest"
        )

    actual_digest = file_digest(path)
    if actual_digest != manifest.get("file_sha256"):
        raise ArchiveError(
            "archive digest mismatch: the file changed after the manifest was written"
        )

    rows: list[dict[str, Any]] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ArchiveError(f"line {number} is not valid JSON: {exc}") from exc
        if not isinstance(row, dict):
            raise ArchiveError(f"line {number} is not an audit event object")
        rows.append(row)
    if len(rows) != manifest.get("line_count"):
        raise ArchiveError(
            f"line count mismatch: manifest says {manifest.get('line_count')}, file has {len(rows)}"
        )
    last_id = rows[-1].get("id") if rows else None
    if last_id != manifest.get("last_audit_id"):
        raise ArchiveError(
            "last audit id mismatch: "
            f"manifest says {manifest.get('last_audit_id')}, file has {last_id}"
        )

    root = manifest.get("root")
    if not isinstance(root, dict) or not {
        "tree_size",
        "root_hash",
        "signed_at",
        "signature",
    } <= set(root):
        raise ArchiveError("manifest root is incomplete")
    if not isinstance(root["tree_size"], int) or root["tree_size"] < len(rows):
        raise ArchiveError("manifest root tree_size is smaller than the archived rows")
    verifier = verify_root_signature or _verify_root_signature
    verifier(root)
    return {
        "file": str(path),
        "manifest": str(target),
        "line_count": len(rows),
        "last_audit_id": last_id,
        "tree_size": root["tree_size"],
        "root_hash": root["root_hash"],
        "complete": root["tree_size"] == len(rows),
    }
