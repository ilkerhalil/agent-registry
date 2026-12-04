"""FastAPI uygulaması: middleware, router'lar ve hata eşlemesi."""

from typing import Any

from agent_registry_sdk.signing import SignerError
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from psycopg.errors import IntegrityError

from ..auth import AuthError
from ..middleware import BodySizeLimitMiddleware, RateLimitMiddleware
from ..observability import RequestContextMiddleware, setup_telemetry
from ..service import RegistryError
from .routes_core import router as core_router
from .routes_governance import router as governance_router
from .routes_ops import router as ops_router
from .routes_runtime import router as runtime_router


def create_app() -> FastAPI:
    app = FastAPI(title="Agent Registry", version="0.2.0")
    app.add_middleware(BodySizeLimitMiddleware)
    app.add_middleware(RateLimitMiddleware)
    app.add_middleware(RequestContextMiddleware)
    setup_telemetry(app)

    app.include_router(core_router)
    app.include_router(runtime_router)
    app.include_router(governance_router)
    app.include_router(ops_router)

    @app.exception_handler(IntegrityError)
    async def _integrity_error(_request, exc: IntegrityError):
        """Yarış koşulu: DB kısıtı son savunma hattı."""
        return JSONResponse(
            status_code=409,
            content={"error": "constraint_violation", "message": str(exc).splitlines()[0]},
        )

    @app.exception_handler(RegistryError)
    async def _registry_error(_request, exc: RegistryError):
        content: dict[str, Any] = {"error": exc.code, "message": exc.message}
        if exc.detail:
            content["detail"] = exc.detail
        return JSONResponse(status_code=exc.status, content=content)

    @app.exception_handler(SignerError)
    async def _signer_error(_request, exc: SignerError):
        """İmza anahtarı yoksa 500 değil, anlaşılır bir 503: fail-closed."""
        return JSONResponse(
            status_code=503,
            content={
                "error": "signer_unavailable",
                "message": f"signing is not configured: {exc}",
            },
        )

    @app.exception_handler(AuthError)
    async def _auth_error(_request, exc: AuthError):
        headers = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else None
        return JSONResponse(
            status_code=exc.status,
            content={"error": exc.code, "message": exc.message},
            headers=headers,
        )

    return app


app = create_app()
