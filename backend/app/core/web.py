"""Common JSON errors and security response headers for both isolated web applications."""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.core.errors import AppError
from app.schemas.contracts import ErrorBody, Fault

HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; "
    "img-src 'self' data:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
}


def error(status: int, code: str, message: str) -> JSONResponse:
    payload = ErrorBody(error=Fault(code=code, message=message))
    return JSONResponse(payload.model_dump(), status_code=status, headers=HEADERS)


def handle_errors(instance: FastAPI):
    @instance.exception_handler(AppError)
    async def app_error(_: Request, exc: AppError):
        return error(exc.status, exc.code, exc.message)

    @instance.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError):
        return error(422, "invalid_input", "输入格式有误，请检查字段、长度与确认选项。")

    @instance.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException):
        return error(exc.status_code, "http_error", "没有找到请求的资源或方法。")
