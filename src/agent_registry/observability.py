"""Request-id, yapılandırılmış erişim logu ve opsiyonel OpenTelemetry."""

from __future__ import annotations

import json
import logging
import time
import uuid

logger = logging.getLogger("agent_registry.access")

REQUEST_ID_HEADER = b"x-request-id"


def setup_telemetry(app) -> bool:
    """`[otel]` extra'sı kuruluysa FastAPI'yi enstrümante eder; değilse no-op."""
    try:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    except ImportError:
        return False
    FastAPIInstrumentor.instrument_app(app)
    return True


class RequestContextMiddleware:
    """Her isteğe request-id ekler ve tek satır JSON erişim logu yazar."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        headers = dict(scope.get("headers") or [])
        request_id = (headers.get(REQUEST_ID_HEADER) or b"").decode("latin-1").strip()
        if not request_id:
            request_id = uuid.uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id

        started = time.perf_counter()
        status = 500

        async def send_with_request_id(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message.setdefault("headers", []).append(
                    (REQUEST_ID_HEADER, request_id.encode("ascii", "ignore"))
                )
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            client = scope.get("client")
            logger.info(
                json.dumps(
                    {
                        "request_id": request_id,
                        "method": scope.get("method"),
                        "path": scope.get("path"),
                        "status": status,
                        "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                        "client": client[0] if client else None,
                    }
                )
            )
