"""Örnek: araç geçidinin önünde `GateCheck` — dondurma, grant ve politika bağlamı.

`GateCheck` karar vermez; dondurma durumunu TTL'li önbellekten okur, imzalı grant'ı
doğrular (audience = araç adı) ve bağlamı `demo_policy`ye geçirir. Gerçek kurulumda
`demo_policy` yerine Cedar/OPA değerlendirmesi konur; taint tespiti ve kota bu paketin
işi değildir. Çalıştırmak için: `REGISTRY_BASE_URL`, `REGISTRY_API_KEY`,
`REGISTRY_SIGNING_KEY` (grant doğrulama anahtarı).
"""

from __future__ import annotations

import os
from typing import Any

from docket.gateway import GateCheck
from docket.signers import HmacSigner
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field


class CallIn(BaseModel):
    tool: str = Field(min_length=1)
    grant: str = Field(min_length=1)
    required_scopes: list[str] = Field(default_factory=list)
    context: dict[str, Any] = Field(default_factory=dict)


def demo_policy(context: dict[str, Any]) -> bool:
    """Politika motorunun yerine geçen örnek karar.

    Kirlenmiş (tainted) bir çalışma onay kimliği taşımıyorsa araç çağrısı reddedilir;
    toplu kayıt sayısı 1000'i aşarsa da reddedilir. Bkz. `docs/policy-export.md`
    (Cedar/Rego kuralları 3 ve 4).
    """
    if context.get("batch_records", 0) > 1000:
        return False
    if context.get("tainted") and not context.get("approval_ids"):
        return False
    return True


def build_app(gate: GateCheck) -> FastAPI:
    """Rota, `GateCheck.check` kararını HTTP durumuna çevirir; iş mantığı 200'de çalışır."""
    app = FastAPI(title="Gateway adapter example")

    @app.post("/call")
    def call(body: CallIn, x_agent_grant: str | None = Header(default=None)):
        token = x_agent_grant or body.grant
        decision = gate.check(
            body.tool,
            token,
            required_scopes=body.required_scopes,
            context=body.context,
            decide=demo_policy,
        )
        if not decision.allowed:
            raise HTTPException(
                status_code=decision.status,
                detail={"reason": decision.reason, "context": decision.context},
            )
        return {"allowed": True, "context": decision.context}

    return app


def _app_from_env() -> FastAPI:  # pragma: no cover - gerçek registry'ye bağlanır
    gate = GateCheck(
        base_url=os.environ["REGISTRY_BASE_URL"],
        api_key=os.environ["REGISTRY_API_KEY"],
        tenant=os.environ.get("REGISTRY_TENANT", "denizbank"),
        agent=os.environ.get("REGISTRY_AGENT", "claim-triage"),
        grant_verifier=HmacSigner(os.environ["REGISTRY_SIGNING_KEY"]),
    )
    return build_app(gate)


if __name__ == "__main__":  # pragma: no cover
    import uvicorn

    uvicorn.run(_app_from_env(), host="127.0.0.1", port=8090)
