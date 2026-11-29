"""Terfi ve yaşam döngüsü geçişleri."""

from .. import store
from ..db import transaction
from ..gate import gate_passed
from ..manifest import AgentManifest
from ..states import TransitionError, check_transition
from .catalogs import _evaluate_gate, _gate_payload
from .common import RegistryError, _require_version, next_patch
from .registry import create_version, validate_version


def promote_version(
    *,
    tenant: str,
    name: str,
    semver: str,
    actor: str,
    env: str = "prod",
    source_ip: str | None = None,
) -> dict:
    rejection: list | None = None
    with transaction():
        version = _require_version(tenant, name, semver)
        agent = store.get_agent(tenant, name)
        if agent and agent["retired_at"]:
            raise RegistryError(
                "a retired agent cannot be promoted", status=409, code="agent_retired"
            )
        if version["state"] not in ("validated", "candidate", "active"):
            raise RegistryError(
                f"promotion requires validated/candidate/active (current: {version['state']})",
                status=409,
                code="not_validated",
            )

        manifest = AgentManifest.model_validate(version["manifest_json"])
        checks = _evaluate_gate(tenant, manifest, version)
        previous_env = store.get_active_deployment(version["agent_id"], env)
        previous_active = store.get_active_version(version["agent_id"]) if env == "prod" else None
        from_version = previous_env["id"] if previous_env else None
        if from_version is None and previous_active and previous_active["id"] != version["id"]:
            from_version = previous_active["id"]
        before_hash = (
            previous_env["manifest_hash"]
            if previous_env
            else (previous_active["manifest_hash"] if previous_active else None)
        )

        if not gate_passed(checks):
            # kapı geçmedi: reddi kaydet, sürüm durumunu değiştirme
            store.insert_promotion(
                from_version=from_version,
                to_version=version["id"],
                gate_results=_gate_payload(checks),
                approver=actor,
                decision="rejected",
            )
            store.insert_audit(
                actor=actor,
                action="version.promote_rejected",
                object_type="version",
                object_id=f"{tenant}/{name}@{semver}",
                before_hash=before_hash,
                after_hash=version["manifest_hash"],
                detail={"env": env, "failed": [c.name for c in checks if not c.passed]},
                source_ip=source_ip,
            )
            rejection = checks
        else:
            if env == "prod":
                if version["state"] != "active":
                    check_transition(version["state"], "active")
                    if previous_active and previous_active["id"] != version["id"]:
                        check_transition(previous_active["state"], "deprecated")
                        store.set_state(previous_active["id"], "deprecated")
                        store.stop_deployments(previous_active["id"])
                    store.set_state(version["id"], "active")
            elif version["state"] == "validated":
                # prod dışı terfi: aktif sürüm değişmez, sürüm aday olur
                check_transition(version["state"], "candidate")
                store.set_state(version["id"], "candidate")

            store.stop_env_deployments(version["agent_id"], env)
            deployment = store.insert_deployment(
                version_id=version["id"],
                agent_id=version["agent_id"],
                env=env,
                deployed_by=actor,
                config_hash=version["manifest_hash"],
            )
            record = store.insert_promotion(
                from_version=from_version,
                to_version=version["id"],
                gate_results=_gate_payload(checks),
                approver=actor,
                decision="approved",
            )
            store.insert_audit(
                actor=actor,
                action="version.promote",
                object_type="version",
                object_id=f"{tenant}/{name}@{semver}",
                before_hash=before_hash,
                after_hash=version["manifest_hash"],
                detail={"env": env, "replaced": previous_env["semver"] if previous_env else None},
                source_ip=source_ip,
            )

    if rejection is not None:
        failures = "; ".join(f"{c.name}: {c.detail}" for c in rejection if not c.passed)
        raise RegistryError(f"gate failed — {failures}", status=409, code="gate_failed")

    final_state = "active" if env == "prod" or version["state"] == "active" else "candidate"
    return {
        "semver": semver,
        "state": final_state,
        "env": env,
        "promotion_id": record["id"],
        "replaced": previous_env["semver"] if previous_env else None,
        "deployment_id": deployment["id"],
    }


def retire_agent(*, tenant: str, name: str, actor: str, source_ip: str | None = None) -> dict:
    """Ajanı emekliye ayırır; deployment'ları kapatır ve audit yazar."""
    with transaction():
        agent = store.get_agent(tenant, name)
        if not agent:
            raise RegistryError(
                f"{tenant}/{name} is not registered", status=404, code="agent_not_found"
            )
        retired = store.retire_agent(tenant, name)
        if retired is None:
            raise RegistryError(
                f"{tenant}/{name} is already retired", status=409, code="agent_already_retired"
            )
        store.stop_agent_deployments(agent["id"])
        store.insert_audit(
            actor=actor,
            action="agent.retire",
            object_type="agent",
            object_id=f"{tenant}/{name}",
            detail={"retired_at": retired["retired_at"].isoformat()},
            source_ip=source_ip,
        )
    return {"tenant": tenant, "name": name, "retired_at": retired["retired_at"]}


def rollback_version(
    *,
    tenant: str,
    name: str,
    semver: str,
    actor: str,
    env: str = "prod",
    source_ip: str | None = None,
) -> dict:
    """Hedef sürümün manifestinden yeni bir sürüm açar ve terfi ettirir.

    Mevcut sürüm satırı değişmez; rollback de yeni sürüm açmakla yapılır. Eval
    kanıtı hedeften kopyalanır, kapı yine sunucuda koşar.
    """
    version = _require_version(tenant, name, semver)
    agent = store.get_agent(tenant, name)
    if agent and agent["retired_at"]:
        raise RegistryError(
            "a retired agent cannot be rolled back", status=409, code="agent_retired"
        )
    active = store.get_active_deployment(agent["id"], env)
    if active and active["id"] == version["id"]:
        raise RegistryError(
            f"{semver} is already active in {env}", status=409, code="already_active"
        )
    if version["state"] in ("blocked", "draft"):
        raise RegistryError(
            f"cannot roll back to a {version['state']} version",
            status=409,
            code="invalid_transition",
        )
    if not version.get("eval_result"):
        raise RegistryError(
            "target version has no eval result to carry over",
            status=409,
            code="no_eval_to_rollback",
        )

    new_semver = next_patch([row["semver"] for row in store.list_versions(agent["id"])])
    manifest = AgentManifest.model_validate({**version["manifest_json"], "version": new_semver})
    created = create_version(
        tenant=tenant, name=name, manifest=manifest, actor=actor, source_ip=source_ip
    )
    validate_version(
        tenant=tenant,
        name=name,
        semver=new_semver,
        eval_result=version["eval_result"],
        actor=actor,
        source_ip=source_ip,
    )
    store.insert_audit(
        actor=actor,
        action="version.rollback",
        object_type="version",
        object_id=f"{tenant}/{name}@{new_semver}",
        after_hash=created["manifest_hash"],
        detail={"from": semver, "to": new_semver, "env": env},
        source_ip=source_ip,
    )
    promoted = promote_version(
        tenant=tenant, name=name, semver=new_semver, actor=actor, env=env, source_ip=source_ip
    )
    return {"rolled_back_from": semver, **promoted}


def transition(
    *, tenant: str, name: str, semver: str, target: str, actor: str, source_ip: str | None = None
) -> dict:
    with transaction():
        version = _require_version(tenant, name, semver)
        try:
            check_transition(version["state"], target)
        except TransitionError as exc:
            raise RegistryError(str(exc), status=409, code="invalid_transition") from exc
        store.set_state(version["id"], target)
        if target in ("deprecated", "retired", "blocked"):
            store.stop_deployments(version["id"])
        store.insert_audit(
            actor=actor,
            action=f"version.{target}",
            object_type="version",
            object_id=f"{tenant}/{name}@{semver}",
            after_hash=version["manifest_hash"],
            detail={"from": version["state"], "to": target},
            source_ip=source_ip,
        )
    return {"semver": semver, "state": target, "previous_state": version["state"]}
