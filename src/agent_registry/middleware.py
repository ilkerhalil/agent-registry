"""İstek sertleştirme: gövde boyutu ve basit sabit-pencere hız sınırı.

Hız sınırı süreç içidir (tek örnek); çok örnekli kurulumda ingress/API gateway
katmanında ayrıca uygulanmalıdır. Varsayılan 0 = kapalı.
"""

from __future__ import annotations

import json
import threading
import time

from .config import get_settings

EXEMPT_PATHS = {"/healthz", "/readyz", "/ui"}
_WINDOWS: dict[str, tuple[float, int]] = {}
_LOCK = threading.Lock()


def reset_rate_limit() -> None:
    """Testler ve yeniden yapılandırma için pencere durumunu temizler."""
    with _LOCK:
        _WINDOWS.clear()


def _reject(status: int, code: str, message: str, headers: list | None = None) -> tuple:
    body = json.dumps({"error": code, "message": message}).encode("utf-8")
    response_headers = [(b"content-type", b"application/json")]
    response_headers.extend(headers or [])
    return status, response_headers, body


class BodySizeLimitMiddleware:
    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        limit = get_settings().max_body_bytes
        headers = dict(scope.get("headers") or [])
        raw = headers.get(b"content-length")
        if raw is not None:
            try:
                size = int(raw)
            except ValueError:
                size = 0
            if limit > 0 and size > limit:
                status, response_headers, body = _reject(
                    413, "payload_too_large", f"request body exceeds {limit} bytes"
                )
                await send(
                    {"type": "http.response.start", "status": status, "headers": response_headers}
                )
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)


class RateLimitMiddleware:
    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        limit = get_settings().rate_limit_per_minute
        path = scope.get("path", "")
        if limit <= 0 or path in EXEMPT_PATHS:
            return await self.app(scope, receive, send)

        client = scope.get("client")
        key = client[0] if client else "unknown"
        now = time.monotonic()
        with _LOCK:
            window_start, count = _WINDOWS.get(key, (now, 0))
            if now - window_start >= 60:
                window_start, count = now, 0
            count += 1
            _WINDOWS[key] = (window_start, count)

        remaining = max(limit - count, 0)
        if count > limit:
            retry_after = max(int(60 - (now - window_start)), 1)
            status, response_headers, body = _reject(
                429,
                "rate_limited",
                f"rate limit exceeded ({limit}/minute)",
                [(b"retry-after", str(retry_after).encode("ascii"))],
            )
            await send(
                {"type": "http.response.start", "status": status, "headers": response_headers}
            )
            await send({"type": "http.response.body", "body": body})
            return

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                message.setdefault("headers", [])
                message["headers"].append(
                    (b"x-ratelimit-remaining", str(remaining).encode("ascii"))
                )
            await send(message)

        await self.app(scope, receive, send_with_headers)
