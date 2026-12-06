"""RFC 9457 problem+json."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fireside_kernel.context import trace_id
from fireside_kernel.errors import HTTP_STATUS_BY_CODE, DomainError, ErrorCode
from fireside_kernel.redaction import Redactor
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)

MEDIA_TYPE = "application/problem+json"

_HTTP_CODES = {
    404: ErrorCode.E_NOT_FOUND,
    401: ErrorCode.E_AUTH_REQUIRED,
    403: ErrorCode.E_VISIBILITY_DENIED,
    413: ErrorCode.E_PAYLOAD_TOO_LARGE,
    405: ErrorCode.E_VALIDATION,
}


class RateLimited(DomainError):
    """Request throttling with a retry interval."""

    def __init__(self, retry_after_s: int) -> None:
        super().__init__(
            ErrorCode.E_VALIDATION,
            f"Too many attempts. Retry in {retry_after_s} seconds",
            {"reason": "rate_limited", "retry_after_s": retry_after_s},
        )
        self.retry_after_s = retry_after_s


def _unwrap(exc: BaseException | None) -> BaseException | None:
    """Extract a domain exception from its wrapper."""
    while isinstance(exc, BaseExceptionGroup) and len(exc.exceptions) == 1:
        exc = exc.exceptions[0]
    return exc


def problem(
    code: ErrorCode,
    detail: str,
    *,
    status: int | None = None,
    errors: list[Any] | None = None,
    extra: dict[str, Any] | None = None,
) -> JSONResponse:
    status = status or HTTP_STATUS_BY_CODE[code]
    body: dict[str, Any] = {
        "type": f"https://fireside.dev/errors/{code.value}",
        "title": code.value,
        "status": status,
        "detail": Redactor.redact(detail),
        "code": code.value,
        "trace_id": trace_id.get(),
    }
    if errors:
        body["errors"] = Redactor.redact_obj(errors)
    if extra:
        body["details"] = Redactor.redact_obj(extra)
    return JSONResponse(body, status_code=status, media_type=MEDIA_TYPE)


def _domain_response(exc: DomainError) -> JSONResponse:
    if isinstance(exc, RateLimited):
        logger.info("rate limited %s: %s %s", exc.code.value, exc.message, exc.details)
        response = problem(exc.code, exc.message, status=429, extra=exc.details)
        response.headers["Retry-After"] = str(exc.retry_after_s)
        return response
    level = logging.WARNING if exc.http_status >= 500 else logging.INFO
    logger.log(level, "domain error %s: %s %s", exc.code.value, exc.message, exc.details)
    errors = exc.details.get("errors") if isinstance(exc.details.get("errors"), list) else None
    return problem(exc.code, exc.message, errors=errors, extra=exc.details)


def install(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def _domain(_: Request, exc: DomainError) -> JSONResponse:
        return _domain_response(exc)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [
            {"path": ".".join(str(x) for x in e.get("loc", ())), "message": e.get("msg", "")} for e in exc.errors()
        ]
        logger.info("request validation failed: %s", errors)
        return problem(ErrorCode.E_VALIDATION, "Invalid request", errors=errors)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        # Unwrap HTTPException through FastAPI body parsing and anyio exception groups.
        inner = _unwrap(exc.__cause__)
        if isinstance(inner, StarletteHTTPException):
            exc = inner
        return problem(_HTTP_CODES.get(exc.status_code, ErrorCode.E_INTERNAL), exc.detail, status=exc.status_code)

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled error")
        return problem(ErrorCode.E_INTERNAL, "Internal server error")

    @app.exception_handler(ExceptionGroup)
    async def _group(request: Request, exc: ExceptionGroup) -> JSONResponse:
        """Convert grouped request failures to a problem response."""
        inner = _unwrap(exc)
        if isinstance(inner, StarletteHTTPException):
            return await _http(request, inner)
        if isinstance(inner, DomainError):
            return await _domain(request, inner)
        if isinstance(inner, RequestValidationError):
            return await _validation(request, inner)
        logger.error("unhandled error group", exc_info=exc)
        return problem(ErrorCode.E_INTERNAL, "Internal server error")
