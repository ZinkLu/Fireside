"""RFC 9457 problem+json（05-cross-cutting.md §3，15-server.md §4.6）。"""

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


def install(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def _domain(_: Request, exc: DomainError) -> JSONResponse:
        level = logging.WARNING if exc.http_status >= 500 else logging.INFO
        logger.log(level, "domain error %s: %s %s", exc.code.value, exc.message, exc.details)
        errors = exc.details.get("errors") if isinstance(exc.details.get("errors"), list) else None
        return problem(exc.code, exc.message, errors=errors, extra=exc.details)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [
            {"path": ".".join(str(x) for x in e.get("loc", ())), "message": e.get("msg", "")} for e in exc.errors()
        ]
        logger.info("request validation failed: %s", errors)
        return problem(ErrorCode.E_VALIDATION, "请求不合法", errors=errors)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = {
            404: ErrorCode.E_NOT_FOUND,
            401: ErrorCode.E_AUTH_REQUIRED,
            403: ErrorCode.E_VISIBILITY_DENIED,
            413: ErrorCode.E_PAYLOAD_TOO_LARGE,
            405: ErrorCode.E_VALIDATION,
        }.get(exc.status_code, ErrorCode.E_INTERNAL)
        return problem(code, str(exc.detail), status=exc.status_code)

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled error")
        return problem(ErrorCode.E_INTERNAL, "服务内部错误")
