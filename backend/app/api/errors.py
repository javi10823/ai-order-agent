"""Uniform error shape: {"error": {code, message, details, correlation_id}}."""
from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.pipeline.outcome import ExecutionNotFound, InvalidState, StaleDecision
from app.services import order_service
from app.domain.schemas import ErrorBody, ErrorResponse
from app.logging import correlation_id_var

log = logging.getLogger("app.api")


class ApiError(Exception):
    def __init__(self, status_code: int, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.status_code, self.code, self.message, self.details = status_code, code, message, details


def error_response(status: int, code: str, message: str, details: dict[str, Any] | None = None) -> JSONResponse:
    body = ErrorResponse(
        error=ErrorBody(code=code, message=message, details=details, correlation_id=correlation_id_var.get())
    )
    return JSONResponse(status_code=status, content=body.model_dump(mode="json"))


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api(_: Request, e: ApiError):
        return error_response(e.status_code, e.code, e.message, e.details)

    @app.exception_handler(ExecutionNotFound)
    async def _nf(_: Request, e: ExecutionNotFound):
        return error_response(404, "EXECUTION_NOT_FOUND", f"Execution {e} not found")

    @app.exception_handler(InvalidState)
    async def _is(_: Request, e: InvalidState):
        return error_response(409, "INVALID_STATE", str(e), {"status": e.status.value if e.status else None})

    @app.exception_handler(StaleDecision)
    async def _stale(_: Request, e: StaleDecision):
        r = e.response
        return error_response(
            409,
            "STALE_PROPOSAL",
            "The proposal changed or this is not the current version. Review the current proposal.",
            {
                "current_version": r.proposal.version if r.proposal else None,
                "status": r.status.value,
                "proposal": r.proposal.model_dump(mode="json") if r.proposal else None,
            },
        )

    @app.exception_handler(order_service.OrderNotFound)
    async def _onf(_: Request, e: order_service.OrderNotFound):
        return error_response(404, "ORDER_NOT_FOUND", f"Order {e} not found")

    @app.exception_handler(RequestValidationError)
    async def _val(_: Request, e: RequestValidationError):
        errs = [{"loc": list(x["loc"]), "msg": x["msg"], "type": x["type"]} for x in e.errors()]
        return error_response(422, "VALIDATION_ERROR", "Request validation failed", {"errors": errs})

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, e: StarletteHTTPException):
        code = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}.get(e.status_code, "HTTP_ERROR")
        return error_response(e.status_code, code, str(e.detail))
