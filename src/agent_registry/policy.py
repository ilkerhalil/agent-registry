"""Policy-as-code: aktif kurallar manifeste uygulanır.

Kurallar (hepsi opsiyonel):
- `require_human_gate_for_criticality`: bu kritiklikteki ajan human_gate taşımalı
- `max_budget_usd_per_task`: model bütçesi bu değeri aşamaz
- `max_latency_p95_ms`: manifestin p95 hedefi bu değeri aşamaz
- `deny_tools`: bu araçlar manifestte bulunamaz
- `allow_tools`: yalnız bu araçlar kullanılabilir (allow-list)
- `deny_models`: bu modeller manifestte bulunamaz
- `max_data_scopes`: manifest en fazla bu kadar veri kapsamı isteyebilir
- `min_success_rate`: eval başarı oranı en az bu değer olmalı
- `require_attestation`: eval sonucu imzalı olmalı
- `required_approvals_for_criticality`: kritikliğe göre zorunlu onay sayısı

Kural adları yazılırken doğrulanır (`validate_rules`): `max_budget_usd_per_taskk` gibi bir yazım
hatası sessizce yok sayılmaz, 422 döner. Böylece değerlendirme tarafında bilinmeyen anahtar kalmaz.
"""

from __future__ import annotations

import hashlib
from typing import Any

from .artifacts import canonical_bytes
from .manifest import AgentManifest

KNOWN_RULES = {
    "require_human_gate_for_criticality",
    "max_budget_usd_per_task",
    "max_latency_p95_ms",
    "deny_tools",
    "allow_tools",
    "deny_models",
    "max_data_scopes",
    "min_success_rate",
    "require_attestation",
    "required_approvals_for_criticality",
}


def policy_hash(rules: dict) -> str:
    return "sha256:" + hashlib.sha256(canonical_bytes(rules)).hexdigest()


def validate_rules(rules: Any) -> list[str]:
    """Kural kümesini yazım/şekil açısından denetler; sorun listesi döner (boşsa geçerli)."""
    if not isinstance(rules, dict) or not rules:
        return ["rules must be a non-empty object"]
    problems: list[str] = []
    unknown = sorted(set(rules) - KNOWN_RULES)
    if unknown:
        problems.append(f"unknown rule(s): {unknown}")

    def _numbers(key: str, *, low: float | None = None, high: float | None = None) -> None:
        value = rules.get(key)
        if value is None:
            return
        if isinstance(value, bool) or not isinstance(value, int | float):
            problems.append(f"{key} must be a number")
        elif low is not None and value < low:
            problems.append(f"{key} must be >= {low}")
        elif high is not None and value > high:
            problems.append(f"{key} must be <= {high}")

    def _string_list(key: str) -> None:
        value = rules.get(key)
        if value is None:
            return
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            problems.append(f"{key} must be a list of strings")

    _numbers("max_budget_usd_per_task", low=0)
    _numbers("max_latency_p95_ms", low=1)
    _numbers("max_data_scopes", low=0)
    _numbers("min_success_rate", low=0, high=1)
    for key in ("deny_tools", "allow_tools", "deny_models", "require_human_gate_for_criticality"):
        _string_list(key)
    approvals = rules.get("required_approvals_for_criticality")
    if approvals is not None and (
        not isinstance(approvals, dict)
        or not all(
            isinstance(k, str) and isinstance(v, int) and not isinstance(v, bool) and v >= 1
            for k, v in approvals.items()
        )
    ):
        problems.append("required_approvals_for_criticality must map criticality to an int >= 1")
    if "require_attestation" in rules and not isinstance(rules["require_attestation"], bool):
        problems.append("require_attestation must be a boolean")
    return problems


def combined_hash(policies: list[dict]) -> str | None:
    """Aktif politikaların kimlik+hash birleşimi (promotion kaydında görünür)."""
    if not policies:
        return None
    joined = "|".join(
        sorted(f"{p['tenant']}/{p['name']}@{p['version']}:{p['hash']}" for p in policies)
    )
    return "sha256:" + hashlib.sha256(joined.encode("utf-8")).hexdigest()


def evaluate(
    rules: dict,
    manifest: AgentManifest,
    agent: dict | None,
    success_rate: float | None = None,
) -> list[str]:
    """Kuralları manifeste (ve varsa eval kanıtına) uygular; problem listesi döner."""
    problems: list[str] = []

    criticality = (agent or {}).get("criticality")
    required_for = rules.get("require_human_gate_for_criticality") or []
    if criticality in required_for and not manifest.human_gate:
        problems.append(f"criticality {criticality} requires human_gate")

    max_budget = rules.get("max_budget_usd_per_task")
    if max_budget is not None:
        budget = manifest.model_policy.budget_usd_per_task
        if budget > float(max_budget):
            problems.append(f"budget {budget} exceeds policy maximum {max_budget}")

    max_latency = rules.get("max_latency_p95_ms")
    if max_latency is not None:
        latency = manifest.model_policy.max_latency_p95_ms
        if latency > float(max_latency):
            problems.append(f"p95 latency {latency} ms exceeds policy maximum {max_latency} ms")

    denied = set(rules.get("deny_tools") or [])
    blocked = sorted(denied & set(manifest.tools))
    if blocked:
        problems.append(f"denied tools: {blocked}")

    allowed = rules.get("allow_tools")
    if allowed is not None:
        outside = sorted(set(manifest.tools) - set(allowed))
        if outside:
            problems.append(f"tools outside the allow-list: {outside}")

    denied_models = set(rules.get("deny_models") or [])
    used_models = {
        model
        for model in (manifest.model_policy.primary, manifest.model_policy.escalate_to)
        if model
    }
    blocked_models = sorted(denied_models & used_models)
    if blocked_models:
        problems.append(f"denied models: {blocked_models}")

    max_scopes = rules.get("max_data_scopes")
    if max_scopes is not None and len(manifest.data_scopes) > int(max_scopes):
        problems.append(
            f"{len(manifest.data_scopes)} data scopes exceed policy maximum {max_scopes}"
        )

    min_rate = rules.get("min_success_rate")
    if min_rate is not None:
        if success_rate is None:
            problems.append(f"policy requires success_rate >= {min_rate} but no eval result exists")
        elif success_rate < float(min_rate):
            problems.append(f"success_rate {success_rate} is below policy minimum {min_rate}")

    return problems


def required_approvals(policies: list[dict], agent: dict | None, default: int) -> int:
    """Politikalar global onay sayısını yalnız yukarı taşıyabilir."""
    required = default
    criticality = (agent or {}).get("criticality")
    if not criticality:
        return required
    for policy in policies:
        mapping = policy["rules"].get("required_approvals_for_criticality") or {}
        if criticality in mapping:
            required = max(required, int(mapping[criticality]))
    return required
