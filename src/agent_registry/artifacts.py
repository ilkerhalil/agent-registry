"""Eval artefaktları — içerik adresli depo.

Doğrulama sonucu (eval_result) yalnız DB'de bir JSONB olarak durursa iki şey
kaybolur: sonucun tam gövdesi (suite kırılımı, vaka listesi) ve o gövdenin
değişmediğinin kanıtı. Bu modül sonucu içerik adresli olarak saklar:
anahtar = "sha256:<hex>", gövde dosya sisteminde (ya da S3'te) durur.

Aynı gövde iki kez yazılmaz; anahtar gövdeden üretildiği için okunan artefakt
beklenen hash ile karşılaştırılabilir.
"""

from __future__ import annotations

import os
import re
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Protocol

from docket.canonical import artifact_key, canonical_bytes

__all__ = [
    "ArtifactError",
    "ArtifactStore",
    "FileSystemStore",
    "S3Store",
    "artifact_key",
    "canonical_bytes",
]


class ArtifactError(Exception):
    pass


class ArtifactStore(Protocol):
    def put(self, data: bytes) -> str: ...

    def get(self, key: str) -> bytes: ...

    def exists(self, key: str) -> bool: ...


_HEX_KEY = re.compile(r"^[0-9a-f]{64}$")


class FileSystemStore:
    """İçerik adresli dosya deposu: <root>/<ilk iki hex>/<hex>.json"""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    def _path(self, key: str) -> Path:
        if not key.startswith("sha256:"):
            raise ArtifactError(f"invalid artifact key: {key[:20]}")
        digest = key.removeprefix("sha256:")
        if len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest):
            raise ArtifactError("artifact key is not a sha256 digest")
        return self.root / digest[:2] / f"{digest}.json"

    def put(self, data: bytes) -> str:
        key = artifact_key(data)
        path = self._path(key)
        if path.exists():
            return key
        path.parent.mkdir(parents=True, exist_ok=True)
        # Yarım dosya bırakmamak için önce geçici dosyaya yaz, sonra taşı.
        fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        return key

    def get(self, key: str) -> bytes:
        path = self._path(key)
        if not path.exists():
            raise ArtifactError(f"artifact not found: {key}")
        data = path.read_bytes()
        # İçerik adresli depoda okuma da doğrulanır.
        if artifact_key(data) != key:
            raise ArtifactError("artifact content does not match its key")
        return data

    def exists(self, key: str) -> bool:
        return self._path(key).exists()

    def iter_keys(self) -> Iterator[str]:
        """Depodaki tüm geçerli anahtarları üretir (GC için)."""
        if not self.root.exists():
            return
        for path in sorted(self.root.glob("*/*.json")):
            if _HEX_KEY.match(path.stem):
                yield "sha256:" + path.stem

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)


class S3Store:
    """S3 / MinIO arkası. boto3 istemcisi dışarıdan verilir (test edilebilirlik)."""

    def __init__(self, client, bucket: str, prefix: str = "evals/") -> None:
        self.client = client
        self.bucket = bucket
        self.prefix = prefix

    def _object_name(self, key: str) -> str:
        if not key.startswith("sha256:"):
            raise ArtifactError(f"invalid artifact key: {key[:20]}")
        digest = key.removeprefix("sha256:")
        if len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest):
            raise ArtifactError("artifact key is not a sha256 digest")
        return f"{self.prefix}{digest[:2]}/{digest}.json"

    def put(self, data: bytes) -> str:
        key = artifact_key(data)
        self.client.put_object(
            Bucket=self.bucket,
            Key=self._object_name(key),
            Body=data,
            ContentType="application/json",
        )
        return key

    def get(self, key: str) -> bytes:
        try:
            obj = self.client.get_object(Bucket=self.bucket, Key=self._object_name(key))
        except Exception as exc:  # noqa: BLE001 - istemci hatası tek tipe indirgenir
            raise ArtifactError(f"artifact could not be read: {key}") from exc
        data = obj["Body"].read()
        if artifact_key(data) != key:
            raise ArtifactError("artifact content does not match its key")
        return data

    def exists(self, key: str) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=self._object_name(key))
        except Exception:  # noqa: BLE001
            return False
        return True
