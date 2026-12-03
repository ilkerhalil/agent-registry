"""SQL erişim katmanı — public yüzey.

Modüller: agents · versions · deployments · promotions · audit · catalogs · policies ·
webhooks · metrics. İş kuralı burada YOK; yalnız veri.
"""

from .agents import (
    active_scopes_by_team,
    count_agents,
    get_agent,
    insert_agent,
    list_agents,
    list_tenants,
    retire_agent,
    stop_agent_deployments,
)
from .audit import (
    audit_events,
    audit_events_before,
    audit_export,
    audit_tree_rows,
    insert_audit,
)
from .catalogs import (
    agent_versions_using,
    clear_tool_approval,
    list_models,
    list_teams,
    list_tools,
    upsert_model,
    upsert_team,
    upsert_tool,
)
from .deployments import (
    get_active_deployment,
    get_canary_deployment,
    insert_attestation,
    insert_deployment,
    stop_canary_deployments,
    stop_deployments,
    stop_env_deployments,
)
from .metrics import (
    attestation_outcomes,
    coverage_snapshot,
    metrics_snapshot,
    report_snapshot,
    resolve_counts,
)
from .policies import insert_policy, list_policies
from .promotions import (
    count_approvals,
    expire_pending_promotions,
    get_promotion_context,
    insert_approval,
    insert_promotion,
    set_promotion_decision,
)
from .versions import (
    get_active_version,
    get_version,
    insert_dependencies,
    insert_version,
    list_versions,
    referenced_artifacts,
    set_eval_result,
    set_state,
)
from .webhooks import (
    due_webhook_deliveries,
    list_webhooks,
    mark_delivery_delivered,
    mark_delivery_failed,
    upsert_webhook,
)

__all__ = [
    "active_scopes_by_team",
    "attestation_outcomes",
    "agent_versions_using",
    "audit_events",
    "audit_events_before",
    "audit_export",
    "audit_tree_rows",
    "clear_tool_approval",
    "count_agents",
    "count_approvals",
    "coverage_snapshot",
    "due_webhook_deliveries",
    "expire_pending_promotions",
    "get_active_deployment",
    "get_active_version",
    "get_agent",
    "get_canary_deployment",
    "get_promotion_context",
    "get_version",
    "insert_agent",
    "insert_approval",
    "insert_attestation",
    "insert_audit",
    "insert_dependencies",
    "insert_deployment",
    "insert_policy",
    "insert_promotion",
    "insert_version",
    "list_agents",
    "list_models",
    "list_policies",
    "list_teams",
    "list_tenants",
    "list_tools",
    "list_versions",
    "list_webhooks",
    "mark_delivery_delivered",
    "mark_delivery_failed",
    "metrics_snapshot",
    "referenced_artifacts",
    "report_snapshot",
    "resolve_counts",
    "retire_agent",
    "set_eval_result",
    "set_promotion_decision",
    "set_state",
    "stop_agent_deployments",
    "stop_canary_deployments",
    "stop_deployments",
    "stop_env_deployments",
    "upsert_model",
    "upsert_team",
    "upsert_tool",
    "upsert_webhook",
]
