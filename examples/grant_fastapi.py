"""Örnek: bir araç servisi gelen grant'ı doğrular ve kapsam ister.

Çalıştırmak için `REGISTRY_SIGNING_KEY` (veya Cosign public key) tanımlayın.
Araç, grant'ı `X-Agent-Grant` başlığında taşır; registry'ye her istekte sormaz.
"""

from __future__ import annotations

import os
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException

from agent_registry.grants import GrantError, require_scopes, verify_grant
from agent_registry.signers import Ed25519Signer, HmacSigner

app = FastAPI(title="Grant-protected claims tool")


def grant_dependency(audience: str, key: str | None = None):
    """Verifier'ı istek anında kurar; başlıktaki grant'ı doğrular."""

    def dependency(
        x_agent_grant: Annotated[str | None, Header()] = None,
    ) -> dict:
        if not x_agent_grant:
            raise HTTPException(status_code=401, detail="X-Agent-Grant header is required")
        public_key = os.environ.get("GRANT_PUBLIC_KEY_PATH")
        if public_key:
            signer = Ed25519Signer(public_key_path=public_key)
        else:
            signer = HmacSigner(key or os.environ["REGISTRY_SIGNING_KEY"])
        try:
            return verify_grant(x_agent_grant, signer, audience=audience)
        except GrantError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc

    return dependency


def require_scopes_or_403(grant: dict, *scopes: str) -> None:
    try:
        require_scopes(grant, *scopes)
    except GrantError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@app.get("/claims")
def read_claims(grant: dict = Depends(grant_dependency("claims-service"))):  # noqa: B008
    require_scopes_or_403(grant, "claims:read")
    return {"tenant": grant["tenant"], "agent": grant["agent"]}
