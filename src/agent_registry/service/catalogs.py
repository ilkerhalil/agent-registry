"""Katalog okuma ve sunucu tarafı kapı değerlendirmesi."""

from .. import store
from ..config import get_settings
from ..gate import gate_passed, load_catalogs, run_gate
from ..manifest import AgentManifest
from ..policy import combined_hash, evaluate
from ..signers import get_signer
from .common import _artifact_mismatch, _baseline_eval


def load_catalog_data(tenant: str | None = None) -> dict:
    """Katalogları registry'den okur; boşsa YAML dosyalarına düşer (yerel/CI)."""
    tools = store.list_tools(tenant)
    models = store.list_models(tenant)
    teams = store.list_teams(tenant)
    if not (tools or models or teams):
        return load_catalogs(get_settings().catalog_dir)
    return {
        "tools": {"tools": tools},
        "models": {"models": models},
        "teams": {
            "teams": {
                name: {"on_call": row["on_call"], "allowed_scopes": row["allowed_scopes"]}
                for name, row in teams.items()
            }
        },
    }


def _evaluate_gate(tenant: str, manifest: AgentManifest, version: dict) -> list:
    """Terfi kararı için kapıyı sunucu tarafında yeniden koşar (istemciye güvenilmez)."""
    catalogs = load_catalog_data(tenant)
    conflicts = store.active_scopes_by_team(tenant)
    baseline = _baseline_eval(version["agent_id"], exclude_version_id=version["id"])
    settings = get_settings()

    policies = store.list_policies(tenant)
    agent = store.get_agent(tenant, manifest.agent)
    success_rate = (version.get("eval_result") or {}).get("success_rate")
    policy_problems: list[str] = []
    for policy in policies:
        policy_problems.extend(evaluate(policy["rules"], manifest, agent, success_rate))
    require_attestation = settings.eval_require_attestation or any(
        bool(policy["rules"].get("require_attestation")) for policy in policies
    )

    return run_gate(
        manifest,
        version.get("eval_result"),
        catalogs,
        conflicts,
        baseline=baseline,
        max_regression=settings.eval_max_regression,
        signer=get_signer(settings),
        require_attestation=require_attestation,
        artifact_error=_artifact_mismatch(version),
        policy_problems=policy_problems,
        policy_hash=combined_hash(policies),
        policy_evaluated=bool(policies),
    )


def current_policy_hash(tenant: str) -> str | None:
    """Terfi kararına yazılacak politika kümesinin kimliği."""
    return combined_hash(store.list_policies(tenant))


def _gate_payload(checks: list) -> dict:
    return {
        "source": "registry",
        "passed": gate_passed(checks),
        "checks": [{"name": c.name, "passed": c.passed, "detail": c.detail} for c in checks],
    }
