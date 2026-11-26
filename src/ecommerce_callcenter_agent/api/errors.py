"""Safe HTTP error responses for the API."""
from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError, ResponseValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException


class ApiError(Exception):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        self.status_code = status_code
        self.code = code
        self.message = message
        super().__init__(message)


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorDetail


def _response(
    status: int,
    code: str,
    message: str
) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={
            "error": {
                "code": code,
                "message": message
            }
        }
    )


async def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    return _response(422, "validation_error", "Yêu cầu không hợp lệ.")


async def _http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    status = exc.status_code if 400 <= exc.status_code <= 599 else 500
    return _response(status, "http_error", "Yêu cầu không thể được xử lý.")


async def _api_error(request: Request, exc: ApiError) -> JSONResponse:
    return _response(exc.status_code, exc.code, exc.message)


async def _unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    return _response(500, "internal_error", "Đã xảy ra lỗi nội bộ.")
async def _response_validation_error(request: Request, exc: ResponseValidationError) -> JSONResponse:
    return _response(500, "internal_error", "Đã xảy ra lỗi nội bộ.")


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(ResponseValidationError, _response_validation_error)
    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(ApiError, _api_error)
    app.add_exception_handler(Exception, _unexpected_error)
