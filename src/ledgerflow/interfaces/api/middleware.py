"""FastAPI middleware: correlation IDs, logging, security headers, and rate limiting."""

from __future__ import annotations

import threading
import time
from collections.abc import Awaitable, Callable
from uuid import uuid4

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

from ledgerflow.interfaces.api.errors import error_response
from ledgerflow.observability.context import correlation_id_var
from ledgerflow.observability.logging import get_logger

logger = get_logger(__name__)

CORRELATION_HEADER = "X-Correlation-ID"


class CorrelationAndLoggingMiddleware(BaseHTTPMiddleware):
    """Binds X-Correlation-ID into contextvars, echoes it, adds security headers, logs latency."""

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        cid = request.headers.get(CORRELATION_HEADER) or uuid4().hex
        tok = correlation_id_var.set(cid)
        start = time.perf_counter()
        try:
            response = await call_next(request)
            duration_ms = round((time.perf_counter() - start) * 1000.0, 2)
            response.headers[CORRELATION_HEADER] = cid
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
            if request.url.path not in ("/health", "/metrics", "/v1/stream"):
                logger.info(
                    "http_request",
                    method=request.method,
                    path=request.url.path,
                    status=response.status_code,
                    duration_ms=duration_ms,
                )
            return response
        finally:
            correlation_id_var.reset(tok)


class TokenBucketRateLimiter(BaseHTTPMiddleware):
    """Optional token-bucket rate limiter protecting POST /v1/events on public deploys."""

    def __init__(self, app: object, *, rate_per_second: float = 0.0) -> None:
        super().__init__(app)  # type: ignore[arg-type]
        self._rate = rate_per_second
        self._capacity = max(10.0, rate_per_second * 2.0)
        self._tokens = self._capacity
        self._last = time.monotonic()
        self._lock = threading.Lock()

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        if self._rate > 0 and request.method == "POST" and request.url.path == "/v1/events":
            with self._lock:
                now = time.monotonic()
                elapsed = now - self._last
                self._last = now
                self._tokens = min(self._capacity, self._tokens + elapsed * self._rate)
                if self._tokens < 1.0:
                    return error_response(
                        429,
                        "RATE_LIMITED",
                        "Too many requests; slow down and retry",
                        headers={"Retry-After": "1"},
                    )
                self._tokens -= 1.0
        return await call_next(request)


class MaxBodySizeMiddleware(BaseHTTPMiddleware):
    """Rejects oversized non-multipart request bodies early with HTTP 413."""

    def __init__(self, app: object, *, max_bytes: int = 1024 * 1024) -> None:
        super().__init__(app)  # type: ignore[arg-type]
        self._max_bytes = max_bytes

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        content_type = request.headers.get("content-type", "")
        if not content_type.startswith("multipart/form-data"):
            cl_header = request.headers.get("content-length")
            if cl_header:
                try:
                    if int(cl_header) > self._max_bytes:
                        return error_response(
                            413,
                            "PAYLOAD_TOO_LARGE",
                            f"Request body exceeds {self._max_bytes} bytes",
                        )
                except ValueError:
                    return error_response(
                        400, "BAD_CONTENT_LENGTH", "Invalid Content-Length header"
                    )
        return await call_next(request)
