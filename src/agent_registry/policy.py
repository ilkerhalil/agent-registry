"""Policy-as-code: aktif kurallar manifeste uygulanır.

Kurallar (hepsi opsiyonel):
- `require_human_gate_for_criticality`: bu kritiklikteki ajan human_gate taşımalı
- `max_budget_usd_per_task`: model bütçesi bu değeri aşamaz
- `deny_tools`: bu araçlar manifestte bulunamaz
- `deny_models`: bu modeller manifestte bulunamaz
- `require_attestation`: eval sonucu imzalı olmalı
- `required_approvals_for_criticality`: kritikliğe göre zorunlu onay sayısı
"""

from __future__ import annotations

import hashlib

from .artifacts import canonical_bytes
from .manifest import AgentManifest


def policy_hash(rules: dict) -> str:
    return "sha256:" + hashlib.sha256(canonical_bytes(rules)).hexdigest()


def combined_hash(policies: list[dict]) -> str | None:
    """Aktif politikaların kimlik+hash birleşimi (promotion kaydında görünür)."""
    if not policies:
        return None
    joined = "|".join(
        sorted(f"{p['tenant']}/{p['name']}@{p['version']}:{p['hash']}" for p in policies)
    )
    return "sha256:" + hashlib.sha256(joined.encode("utf-8")).hexdigest()


def evaluate(rules: dict, manifest: AgentManifest, agent: dict | None) -> list[str]:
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

    denied = set(rules.get("deny_tools") or [])
    blocked = sorted(denied & set(manifest.tools))
    if blocked:
        problems.append(f"denied tools: {blocked}")

    denied_models = set(rules.get("deny_models") or [])
    used_models = {
        model
        for model in (manifest.model_policy.primary, manifest.model_policy.escalate_to)
        if model
    }
    blocked_models = sorted(denied_models & used_models)
    if blocked_models:
        problems.append(f"denied models: {blocked_models}")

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
