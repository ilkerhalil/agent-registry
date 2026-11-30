"""Kubernetes ValidatingAdmissionWebhook: yalnız registry ile eşleşen ajan pod'ları.

Pod annotation'ları registry'deki aktif sürümle eşleşmezse pod reddedilir.
Karar mantığı `decide()` içinde saf tutuldu; HTTP katmanı ince.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

ANNOTATION_PREFIX = "registry.io"
ANNOTATIONS = {
    "agent": f"{ANNOTATION_PREFIX}/agent",
    "tenant": f"{ANNOTATION_PREFIX}/tenant",
    "env": f"{ANNOTATION_PREFIX}/env",
    "version": f"{ANNOTATION_PREFIX}/version",
    "manifest-hash": f"{ANNOTATION_PREFIX}/manifest-hash",
}

Resolver = Callable[[str, str, str], Any]


def _value(resolved: Any, name: str) -> Any:
    if isinstance(resolved, dict):
        return resolved.get(name)
    return getattr(resolved, name, None)


def _response(uid: str, allowed: bool, message: str) -> dict:
    return {
        "apiVersion": "admission.k8s.io/v1",
        "kind": "AdmissionReview",
        "response": {
            "uid": uid,
            "allowed": allowed,
            "status": {"message": message},
        },
    }


def decide(review: dict, resolve: Resolver) -> dict:
    """AdmissionReview → allow/deny. Eksik annotation veya registry hatası deny."""
    request = review.get("request") or {}
    uid = str(request.get("uid", ""))
    metadata = (request.get("object") or {}).get("metadata") or {}
    annotations = metadata.get("annotations") or {}

    missing = [key for key in ANNOTATIONS.values() if not annotations.get(key)]
    if missing:
        return _response(uid, False, f"missing annotations: {', '.join(sorted(missing))}")

    tenant = annotations[ANNOTATIONS["tenant"]]
    agent = annotations[ANNOTATIONS["agent"]]
    env = annotations[ANNOTATIONS["env"]]
    try:
        resolved = resolve(tenant, agent, env)
    except Exception as exc:  # noqa: BLE001 - her hata fail-closed
        return _response(uid, False, f"registry resolve failed: {exc}")

    problems = []
    if str(_value(resolved, "tenant")) != tenant:
        problems.append("tenant")
    if str(_value(resolved, "agent")) != agent:
        problems.append("agent")
    if str(_value(resolved, "env")) != env:
        problems.append("env")
    if str(_value(resolved, "version")) != annotations[ANNOTATIONS["version"]]:
        problems.append("version")
    if str(_value(resolved, "manifest_hash")) != annotations[ANNOTATIONS["manifest-hash"]]:
        problems.append("manifest-hash")
    if problems:
        return _response(uid, False, f"registry mismatch: {', '.join(problems)}")
    return _response(uid, True, "agent version matches the registry")


def default_resolver() -> Resolver:
    """Registry'den çözen varsayılan resolver; yapılandırma yoksa her isteği reddeder."""
    from .runtime import AgentRuntime
    from .signers import Ed25519Signer

    base_url = os.environ.get("REGISTRY_URL", "")
    api_key = os.environ.get("REGISTRY_API_KEY", "")
    signing_key = os.environ.get("REGISTRY_SIGNING_KEY", "")
    public_key = os.environ.get("GRANT_PUBLIC_KEY_PATH")
    if not base_url or not api_key or not signing_key:

        def unconfigured(_tenant: str, _agent: str, _env: str):
            raise RuntimeError("admission webhook is not configured")

        return unconfigured

    grant_verifier = Ed25519Signer(public_key_path=public_key) if public_key else None
    cache: dict[str, AgentRuntime] = {}

    def resolve(tenant: str, agent: str, env: str):
        runtime = cache.get(tenant)
        if runtime is None:
            runtime = AgentRuntime(
                base_url=base_url,
                api_key=api_key,
                signing_key=signing_key,
                tenant=tenant,
                grant_verifier=grant_verifier,
            )
            cache[tenant] = runtime
        return runtime.resolve(agent, env=env)

    return resolve


def create_app(resolve: Resolver | None = None) -> FastAPI:
    app = FastAPI(title="Agent Registry Admission", version="0.1.0")
    state: dict[str, Resolver | None] = {"resolver": resolve}

    def get_resolver() -> Resolver:
        resolver = state["resolver"]
        if resolver is None:
            resolver = default_resolver()
            state["resolver"] = resolver
        return resolver

    @app.post("/validate")
    async def validate(request: Request):
        review = await request.json()
        return JSONResponse(decide(review, get_resolver()))

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    return app


app = create_app()
