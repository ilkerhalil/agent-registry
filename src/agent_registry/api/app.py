"""FastAPI uygulaması: middleware, router'lar ve hata eşlemesi."""

from typing import Any

from docket.signing import SignerError
from fastapi import FastAPI
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg.errors import IntegrityError

from ..auth import AuthError
from ..decisions import record_refusal
from ..middleware import BodySizeLimitMiddleware, RateLimitMiddleware
from ..observability import RequestContextMiddleware, setup_telemetry
from ..service import RegistryError
from ..web import WEB_DIR
from .routes_core import router as core_router
from .routes_decisions import router as decisions_router
from .routes_freeze import router as freeze_router
from .routes_governance import router as governance_router
from .routes_inspect import router as inspect_router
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
    app.include_router(decisions_router)
    app.include_router(inspect_router)
    app.include_router(freeze_router)
    app.mount("/ui", StaticFiles(directory=WEB_DIR, html=True), name="ui")

    @app.exception_handler(IntegrityError)
    async def _integrity_error(_request, exc: IntegrityError):
        """Yarış koşulu: DB kısıtı son savunma hattı."""
        return JSONResponse(
            status_code=409,
            content={"error": "constraint_violation", "message": str(exc).splitlines()[0]},
        )

    @app.exception_handler(RegistryError)
    async def _registry_error(request, exc: RegistryError):
        content: dict[str, Any] = {"error": exc.code, "message": exc.message}
        if exc.detail:
            content["detail"] = jsonable_encoder(exc.detail)
        decision_id = record_refusal(
            request=request,
            status=exc.status,
            code=exc.code,
            message=exc.message,
            detail=exc.detail,
        )
        if decision_id:
            content["decision_id"] = decision_id
        return JSONResponse(status_code=exc.status, content=content)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request, exc: RequestValidationError):
        """Şema reddi: gövde neden kabul edilmedi, alan alan."""
        fields = [
            {"loc": ".".join(str(part) for part in error.get("loc", ())), "msg": error.get("msg")}
            for error in exc.errors()
        ]
        content: dict[str, Any] = {
            "error": "invalid_request",
            "message": "request body failed validation",
            "detail": fields,
        }
        decision_id = record_refusal(
            request=request,
            status=422,
            code="invalid_request",
            message="request body failed validation",
            detail={"fields": fields},
        )
        if decision_id:
            content["decision_id"] = decision_id
        return JSONResponse(status_code=422, content=content)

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
    async def _auth_error(request, exc: AuthError):
        headers = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else None
        content: dict[str, Any] = {"error": exc.code, "message": exc.message}
        decision_id = record_refusal(
            request=request, status=exc.status, code=exc.code, message=exc.message
        )
        if decision_id:
            content["decision_id"] = decision_id
        return JSONResponse(status_code=exc.status, content=content, headers=headers)

    return app


app = create_app()
