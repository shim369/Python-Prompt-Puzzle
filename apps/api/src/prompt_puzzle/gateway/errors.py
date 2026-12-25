"""Errors in the OpenAI error format, so that OpenAI SDKs report them correctly."""

from typing import Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

ErrorType = Literal[
    "invalid_request_error",
    "authentication_error",
    "permission_error",
    "not_found_error",
    "conflict_error",
    "rate_limit_error",
    "api_error",
]


class GatewayError(Exception):
    def __init__(
        self,
        status_code: int,
        error_type: ErrorType,
        code: str,
        message: str,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_type = error_type
        self.code = code
        self.message = message
        self.headers = headers


def error_body(error_type: ErrorType, code: str, message: str) -> dict[str, object]:
    return {"error": {"message": message, "type": error_type, "code": code, "param": None}}


async def _gateway_error(_request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, GatewayError)  # noqa: S101 - registered for this type only
    return JSONResponse(
        error_body(error.error_type, error.code, error.message),
        status_code=error.status_code,
        headers=error.headers,
    )


async def _validation_error(_request: Request, error: Exception) -> JSONResponse:
    """400 like OpenAI, and without FastAPI's echo of the submitted values."""
    assert isinstance(error, RequestValidationError)  # noqa: S101
    first = error.errors()[0]
    location = ".".join(str(part) for part in first["loc"] if part != "body")
    return JSONResponse(
        error_body("invalid_request_error", "invalid_request", f"{location}: {first['msg']}"),
        status_code=400,
    )


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(GatewayError, _gateway_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
