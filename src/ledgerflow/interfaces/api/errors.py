"""Consistent error formatting and FastAPI exception handlers."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from ledgerflow.domain.errors import (
    AlreadyReconciledError,
    AlreadyRunningError,
    ConflictError,
    LedgerFlowError,
    OverloadError,
)
from ledgerflow.observability.logging import get_logger

logger = get_logger(__name__)


def error_response(
    status_code: int,
    code: str,
    message: str,
    details: Any = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message, "details": details}},
        headers=headers,
    )


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(ConflictError)
    async def _conflict(_req: Request, exc: ConflictError) -> JSONResponse:
        return error_response(status.HTTP_409_CONFLICT, exc.code, exc.message)

    @app.exception_handler(AlreadyReconciledError)
    async def _already_recon(_req: Request, exc: AlreadyReconciledError) -> JSONResponse:
        return error_response(
            status.HTTP_409_CONFLICT,
            exc.code,
            exc.message,
            {"source_name": exc.source_name, "file_sha256": exc.file_sha256},
        )

    @app.exception_handler(AlreadyRunningError)
    async def _already_running(_req: Request, exc: AlreadyRunningError) -> JSONResponse:
        return error_response(status.HTTP_409_CONFLICT, exc.code, exc.message)

    @app.exception_handler(OverloadError)
    async def _overload(_req: Request, exc: OverloadError) -> JSONResponse:
        return error_response(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            exc.code,
            exc.message,
            {"retry_after": exc.retry_after},
            headers={"Retry-After": str(exc.retry_after)},
        )

    @app.exception_handler(LedgerFlowError)
    async def _domain_error(_req: Request, exc: LedgerFlowError) -> JSONResponse:
        return error_response(status.HTTP_400_BAD_REQUEST, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def _validation(_req: Request, exc: RequestValidationError) -> JSONResponse:
        safe_errors = [
            {
                "loc": list(e.get("loc", ())),
                "msg": str(e.get("msg", "")),
                "type": str(e.get("type", "")),
            }
            for e in exc.errors()
        ]
        return error_response(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "VALIDATION_ERROR",
            "Request validation failed",
            details=safe_errors,
        )

    @app.exception_handler(ValueError)
    async def _value_error(_req: Request, exc: ValueError) -> JSONResponse:
        return error_response(status.HTTP_422_UNPROCESSABLE_CONTENT, "VALIDATION_ERROR", str(exc))

    @app.exception_handler(Exception)
    async def _unhandled(req: Request, exc: Exception) -> JSONResponse:
        # Never leak stack traces to API callers.
        logger.error("unhandled_api_error", path=req.url.path, error=str(exc), exc_info=True)
        return error_response(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "INTERNAL_ERROR",
            "An unexpected internal error occurred",
        )
