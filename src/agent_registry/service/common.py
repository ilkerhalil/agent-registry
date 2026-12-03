"""Servis katmanının ortak hata tipi ve yardımcıları."""

import json
import re

from .. import store
from ..artifacts import ArtifactError, FileSystemStore, canonical_bytes
from ..config import get_settings


class RegistryError(Exception):
    """API hatası. `detail` istemciye yapılandırılmış ek bilgi taşır (ör. denenen bölgeler)."""

    def __init__(
        self,
        message: str,
        status: int = 400,
        code: str = "registry_error",
        detail: dict | None = None,
    ):
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code
        self.detail = detail or {}


def _artifact_store() -> FileSystemStore:
    return FileSystemStore(get_settings().artifact_dir)


def _artifact_mismatch(version: dict) -> str | None:
    """Saklanan eval_result ile içerik adresli artefakt aynı mı? None = sorun yok."""
    key = version.get("eval_artifact")
    if not key:
        return None
    try:
        data = _artifact_store().get(key)
    except ArtifactError as exc:
        return f"eval artifact is unreadable: {exc}"
    try:
        stored = json.loads(data)
    except json.JSONDecodeError:
        return "eval artifact is not valid JSON"
    if canonical_bytes(stored) != canonical_bytes(version.get("eval_result") or {}):
        return "eval artifact does not match the stored eval result"
    return None


def _baseline_eval(agent_id: int, exclude_version_id: int | None = None) -> dict | None:
    """Karşılaştırma tabanı: ajanın aktif sürümünün eval sonucu."""
    active = store.get_active_version(agent_id)
    if not active or active["id"] == exclude_version_id:
        return None
    result = active.get("eval_result") or {}
    rate = result.get("success_rate")
    if rate is None:
        return None
    return {"version": active["semver"], "success_rate": float(rate)}


SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


def next_patch(semvers: list[str]) -> str:
    """En yüksek sürümün patch'ini bir artırır (rollback yeni satır açar)."""
    parsed: list[tuple[int, int, int]] = []
    for semver in semvers:
        match = SEMVER_RE.match(semver)
        if match:
            major, minor, patch = (int(part) for part in match.groups())
            parsed.append((major, minor, patch))
    if not parsed:
        raise RegistryError(
            "no versions to derive the next semantic version from",
            status=409,
            code="no_versions",
        )
    major, minor, patch = max(parsed)
    return f"{major}.{minor}.{patch + 1}"


def _require_version(tenant: str, name: str, semver: str) -> dict:
    agent = store.get_agent(tenant, name)
    if not agent:
        raise RegistryError(
            f"{tenant}/{name} is not registered", status=404, code="agent_not_found"
        )
    version = store.get_version(agent["id"], semver)
    if not version:
        raise RegistryError(f"version not found: {semver}", status=404, code="version_not_found")
    return version
