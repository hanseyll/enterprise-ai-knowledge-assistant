"""Request tracing, access logging, metrics and error mapping."""

from __future__ import annotations

import re
import time
import uuid
from collections.abc import Awaitable, Callable

import structlog
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.core import metrics
from app.core.logging import request_id_var
from app.core.security import AuthenticationError
from app.domain import errors

log = structlog.get_logger("http")
_VALID_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")

_STATUS: list[tuple[type[errors.DomainError], int]] = [
    (errors.NotFoundError, 404),
    (errors.PermissionDeniedError, 403),
    (errors.FileTooLargeError, 413),
    (errors.UnsupportedFileTypeError, 415),
    (errors.ValidationFailedError, 422),
    (errors.ExtractionError, 422),
    (errors.DuplicateDocumentError, 409),
    (errors.InvalidStateTransitionError, 409),
    (errors.RateLimitExceededError, 429),
    (errors.ProviderError, 502),
]


def _error(status: int, code: str, message: str, **extra: object) -> JSONResponse:
    body: dict[str, object] = {"code": code, "message": message, "request_id": request_id_var.get()}
    body.update(extra)
    return JSONResponse({"error": body}, status_code=status)


def install(app: FastAPI) -> None:
    @app.middleware("http")
    async def trace(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        incoming = request.headers.get("x-request-id", "")
        request_id = incoming if _VALID_REQUEST_ID.match(incoming) else uuid.uuid4().hex
        token = request_id_var.set(request_id)
        structlog.contextvars.bind_contextvars(request_id=request_id)
        started = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["X-Request-ID"] = request_id
            return response
        finally:
            elapsed = time.perf_counter() - started
            route = request.scope.get("route")
            route_path = getattr(route, "path", "unmatched")  # template, bounded cardinality
            metrics.HTTP_REQUESTS.labels(request.method, route_path, str(status)).inc()
            metrics.HTTP_LATENCY.labels(request.method, route_path).observe(elapsed)
            if route_path not in ("/health/live", "/metrics"):
                log.info(
                    "http.request",
                    method=request.method,
                    path=route_path,
                    status=status,
                    duration_ms=round(elapsed * 1000, 2),
                )
            structlog.contextvars.unbind_contextvars("request_id")
            request_id_var.reset(token)

    @app.exception_handler(errors.DomainError)
    async def domain_error(_: Request, exc: errors.DomainError) -> JSONResponse:
        status = next((s for t, s in _STATUS if isinstance(exc, t)), 400)
        if isinstance(exc, errors.DuplicateDocumentError):
            return _error(status, exc.code, str(exc), existing_document_id=exc.existing_id)
        if isinstance(exc, errors.RateLimitExceededError):
            response = _error(status, exc.code, str(exc))
            response.headers["Retry-After"] = str(exc.retry_after_seconds)
            return response
        if isinstance(exc, errors.ProviderError):
            log.warning("provider.error", error=str(exc))
            return _error(status, exc.code, "upstream AI provider failed; please retry")
        return _error(status, exc.code, str(exc))

    @app.exception_handler(AuthenticationError)
    async def auth_error(_: Request, exc: AuthenticationError) -> JSONResponse:
        response = _error(401, "unauthenticated", str(exc))
        response.headers["WWW-Authenticate"] = "Bearer"
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        details = [{"loc": list(e.get("loc", [])), "msg": e.get("msg", "")} for e in exc.errors()]
        return _error(422, "invalid_request", "request validation failed", details=details)

    @app.exception_handler(Exception)
    async def unhandled(_: Request, exc: Exception) -> JSONResponse:
        log.exception("http.unhandled_error")
        return _error(500, "internal_error", "internal server error")
