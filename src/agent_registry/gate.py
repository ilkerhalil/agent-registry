"""CI kapısı — on iki kontrol (politika ve artefakt uyumu koşullu). DB'den bağımsız."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from .eval_attestation import EvalAttestationError, verify_attestation
from .eval_result import EvalEvidenceError, parse_eval_result
from .manifest import AgentManifest
from .signers import Signer


@dataclass
class Check:
    name: str
    passed: bool
    detail: str


def catalogs_dir() -> Path:
    """Varsayılan katalog dizini: kaynak ağacında repo kökü, kurulu tekerlekte paket içi."""
    repo = Path(__file__).resolve().parents[2] / "catalogs"
    if repo.is_dir():
        return repo
    return Path(__file__).resolve().parent / "catalogs"


def load_catalogs(directory: str | Path) -> dict[str, Any]:
    """tools/models/teams kataloglarını okur.

    Verilen dizin yoksa varsayılan kataloglar kullanılır (`catalogs_dir()`): `pip install
    docket-server` sonrası `docket gate` çalışsın diye. Var olan bir dizin her zaman kazanır.
    """
    directory = Path(directory)
    if not directory.is_dir():
        packaged = catalogs_dir()
        if packaged.is_dir():
            directory = packaged
    out: dict[str, Any] = {}
    for key, filename in (
        ("tools", "tools.yaml"),
        ("models", "models.yaml"),
        ("teams", "teams.yaml"),
        ("servers", "servers.yaml"),
        ("skills", "skills.yaml"),
    ):
        path = directory / filename
        if path.exists():
            out[key] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        else:
            out[key] = {}
    return out


def _tool_names(catalogs: dict) -> set[str]:
    return {t["name"] for t in (catalogs.get("tools") or {}).get("tools", [])}


def _skill_names(catalogs: dict) -> set[str]:
    return {k["name"] for k in (catalogs.get("skills") or {}).get("skills", [])}


def _model_names(catalogs: dict) -> set[str]:
    return {m["name"] for m in (catalogs.get("models") or {}).get("models", [])}


def _teams(catalogs: dict) -> dict:
    return (catalogs.get("teams") or {}).get("teams", {})


def run_gate(
    manifest: dict | AgentManifest,
    eval_result: dict | None,
    catalogs: dict,
    conflicts: list[dict] | None = None,
    baseline: dict | None = None,
    max_regression: float = 0.02,
    signer: Signer | None = None,
    require_attestation: bool = False,
    conflict_error: str | None = None,
    artifact_error: str | None = None,
    policy_problems: list[str] | None = None,
    policy_hash: str | None = None,
    policy_evaluated: bool = False,
) -> list[Check]:
    checks: list[Check] = []

    # 1 — şema
    try:
        m = (
            manifest
            if isinstance(manifest, AgentManifest)
            else AgentManifest.model_validate(manifest)
        )
        checks.append(Check("manifest_schema", True, f"{m.agent}@{m.version}"))
    except ValidationError as exc:
        first = exc.errors()[0]
        checks.append(Check("manifest_schema", False, f"{first['loc']}: {first['msg']}"))
        return checks  # şema yoksa gerisi anlamsız

    # 2 — eval kanıtı: çıplak sayı yetmez
    if not eval_result:
        checks.append(Check("eval_evidence", False, "no eval result supplied"))
        checks.append(Check("eval", False, "no eval result supplied"))
    else:
        try:
            evidence = parse_eval_result(eval_result)
        except EvalEvidenceError as exc:
            checks.append(Check("eval_evidence", False, str(exc)))
        else:
            attestation_problems = []
            try:
                verify_attestation(eval_result, signer, required=require_attestation)
            except EvalAttestationError as exc:
                attestation_problems.append(str(exc))
            signed = "signed" if eval_result.get("attestation") else "unsigned, not required"
            detail = (
                f"{evidence.total_cases} cases · {evidence.dataset_hash[:21]}… · "
                f"{evidence.harness_version} · {signed}"
            )
            checks.append(
                Check(
                    "eval_evidence",
                    not attestation_problems,
                    "; ".join(attestation_problems) or detail,
                )
            )

        problems = []
        if eval_result.get("suite") != m.evals.suite:
            problems.append(f"suite mismatch ({eval_result.get('suite')} != {m.evals.suite})")
        rate = float(eval_result.get("success_rate", 0) or 0)
        if rate < m.evals.min_success_rate:
            problems.append(f"success_rate {rate:.3f} < {m.evals.min_success_rate:.3f}")
        suites = eval_result.get("suites") or {}
        for required in m.evals.must_pass:
            if not (suites.get(required) or {}).get("passed"):
                problems.append(f"required suite failed: {required}")
        if baseline and baseline.get("success_rate") is not None:
            previous = float(baseline["success_rate"])
            if rate < previous - max_regression:
                problems.append(
                    f"regresyon: {rate:.3f} < {previous:.3f} - {max_regression:.3f} "
                    f"(active version {baseline.get('version', '?')})"
                )
        checks.append(
            Check(
                "eval",
                not problems,
                "; ".join(problems) or f"{rate:.3f} ≥ {m.evals.min_success_rate:.3f}",
            )
        )

    # 2b — saklanan eval sonucu ile içerik adresli artefakt aynı mı?
    if artifact_error:
        checks.append(Check("eval_artifact", False, artifact_error))

    # 3 — veri kapsamı ⊆ ekip izinleri
    team = _teams(catalogs).get(m.owner)
    if not team:
        checks.append(Check("data_scopes", False, f"team not defined: {m.owner}"))
        checks.append(Check("team", False, f"team not defined: {m.owner}"))
    else:
        allowed = set(team.get("allowed_scopes") or [])
        extra = sorted(set(m.data_scopes) - allowed)
        checks.append(
            Check(
                "data_scopes", not extra, f"not allowed: {extra}" if extra else "all scopes allowed"
            )
        )
        on_call = team.get("on_call")
        checks.append(
            Check(
                "team", bool(on_call), f"on-call: {on_call}" if on_call else "on-call not defined"
            )
        )

    # 4 — araçlar katalogda
    known_tools = _tool_names(catalogs)
    missing_tools = sorted(set(m.tools) - known_tools)
    checks.append(
        Check(
            "tools",
            not missing_tools,
            f"missing: {missing_tools}" if missing_tools else "all tools registered",
        )
    )

    # 4b — araçların istediği kapsamlar manifestte ilan edilmiş mi
    #    Araç adı katalogda olmak yetmez: yazma yetkisi isteyen bir araç, ajanın hiç ilan
    #    etmediği bir kapsamı kullanıyor olabilir. Kapı bunu terfide söyler, nöbette değil.
    declared_scopes = set(m.data_scopes)
    tool_entries = {
        t["name"]: t for t in (catalogs.get("tools") or {}).get("tools", []) if "name" in t
    }
    undeclared_tools: list[str] = []
    uncovered: list[str] = []
    for name in m.tools:
        entry = tool_entries.get(name)
        if entry is None:
            continue  # katalogda olmayan araç zaten `tools` kontrolünde düştü
        required = entry.get("required_scopes")
        if required is None:
            undeclared_tools.append(name)
            continue
        lacked = [scope for scope in required if scope not in declared_scopes]
        if lacked:
            uncovered.append(f"{name} needs {', '.join(sorted(lacked))}")
    if undeclared_tools:
        checks.append(
            Check(
                "tool_scopes",
                False,
                f"catalog declares no required_scopes for: {sorted(undeclared_tools)}",
            )
        )
    elif uncovered:
        checks.append(
            Check("tool_scopes", False, f"not in data_scopes: {'; '.join(sorted(uncovered))}")
        )
    else:
        checks.append(
            Check(
                "tool_scopes",
                True,
                f"{len(m.tools)} tools within {len(declared_scopes)} declared scopes",
            )
        )

    # 4c — aracın sunucusu hâlâ onaylı mı
    #    Sunucu kaydı bir kimliktir, iptali bir karar. Aracı iptal edilmiş sunucuda bırakmak,
    #    "kapıda zorlanmıyor" demenin en sessiz hâli olurdu: kayıt doğru, çağrı yanlış.
    server_entries = {
        s["name"]: s for s in (catalogs.get("servers") or {}).get("servers", []) if "name" in s
    }
    server_problems: list[str] = []
    for name in m.tools:
        entry = tool_entries.get(name)
        if entry is None:
            continue
        server_name = entry.get("server")
        if not server_name:
            continue
        server = server_entries.get(server_name)
        if server is None:
            server_problems.append(f"{name} names unregistered server {server_name}")
        elif server.get("status") != "approved":
            status = server.get("status")
            label = "pending approval" if status == "pending" else status
            server_problems.append(f"{name} is served by {server_name}, which is {label}")
    if server_problems:
        checks.append(Check("tool_server", False, "; ".join(sorted(server_problems))))
    else:
        linked = [name for name in m.tools if (tool_entries.get(name) or {}).get("server")]
        checks.append(
            Check(
                "tool_server",
                True,
                f"{len(linked)} of {len(m.tools)} tools on an approved server"
                if linked
                else "no tool names a server",
            )
        )

    # 4d — beceriler katalogda
    #    Beceri bir araç değil: istem + araç zinciri + kapsam kümesi. Adı katalogda yoksa
    #    sahipsizdir; kapı sahipsiz bir yeteneği terfi ettirmez.
    declared_skills = list(m.skills or [])
    known_skills = _skill_names(catalogs)
    missing_skills = sorted(set(declared_skills) - known_skills)
    checks.append(
        Check(
            "skills",
            not missing_skills,
            f"missing: {missing_skills}" if missing_skills else "all skills registered",
        )
    )

    # 4e — becerinin istediği kapsamlar ilan edilmiş mi
    #    `branch-router` iki araç kullanıp `branches:write` istiyorsa, manifestin bunu
    #    ilan etmesi gerekir; araçların kapsamı bunu kapsamaz — beceri kendi kapsamını söyler.
    skill_entries = {
        k["name"]: k for k in (catalogs.get("skills") or {}).get("skills", []) if "name" in k
    }
    undeclared_skills: list[str] = []
    uncovered_skills: list[str] = []
    for name in declared_skills:
        entry = skill_entries.get(name)
        if entry is None:
            continue  # katalogda olmayan beceri `skills` kontrolünde düştü
        required = entry.get("required_scopes")
        if required is None:
            undeclared_skills.append(name)
            continue
        lacked = [scope for scope in required if scope not in declared_scopes]
        if lacked:
            uncovered_skills.append(f"{name} needs {', '.join(sorted(lacked))}")
    if undeclared_skills:
        checks.append(
            Check(
                "skill_scopes",
                False,
                f"catalog declares no required_scopes for: {sorted(undeclared_skills)}",
            )
        )
    elif uncovered_skills:
        checks.append(
            Check(
                "skill_scopes", False, f"not in data_scopes: {'; '.join(sorted(uncovered_skills))}"
            )
        )
    else:
        checks.append(
            Check(
                "skill_scopes",
                True,
                f"{len(declared_skills)} skills within {len(declared_scopes)} declared scopes",
            )
        )

    # 5 — modeller katalogda
    known_models = _model_names(catalogs)
    used_models = {x for x in (m.model_policy.primary, m.model_policy.escalate_to) if x}
    missing_models = sorted(used_models - known_models)
    checks.append(
        Check(
            "models",
            not missing_models,
            f"missing: {missing_models}" if missing_models else "all models registered",
        )
    )

    # 7 — kapsam çakışması (başka ekipte aktif aynı kapsam)
    # Kontrol çalıştırılamıyorsa "bilmiyorum" geçti sayılmaz: fail-closed.
    if conflict_error:
        checks.append(Check("scope_conflict", False, f"could not verify: {conflict_error}"))
    else:
        conflicts = conflicts or []
        clashes = [
            f"{c['name']} ({c['owner_team']})"
            for c in conflicts
            if c.get("owner_team") != m.owner and set(c.get("scopes") or []) & set(m.data_scopes)
        ]
        checks.append(
            Check(
                "scope_conflict",
                not clashes,
                f"conflict: {clashes}" if clashes else "no conflict",
            )
        )

    # 8 — policy-as-code: kiracı/global aktif politikalar
    # Yalnız politika tanımlıysa eklenir; tanımsızken kontrol sayısı değişmez.
    if policy_evaluated:
        checks.append(
            Check(
                "policy",
                not policy_problems,
                "; ".join(policy_problems or []) or f"ok ({policy_hash})",
            )
        )

    return checks


def gate_passed(checks: list[Check]) -> bool:
    return all(c.passed for c in checks)
