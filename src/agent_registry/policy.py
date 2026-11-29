"""Policy-as-code: aktif kurallar manifeste uygulanır.

Kurallar (hepsi opsiyonel):
- `require_human_gate_for_criticality`: bu kritiklikteki ajan human_gate taşımalı
- `max_budget_usd_per_task`: model bütçesi bu değeri aşamaz
- `deny_tools`: bu araçlar manifestte bulunamaz
- `require_attestation`: eval sonucu imzalı olmalı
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

    return problems
