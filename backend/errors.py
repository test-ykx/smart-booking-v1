from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException


class ApiError(Exception):
    def __init__(
        self, status: int, code: str, message: str, details: dict | None = None
    ):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = details or {}


def error_response(error: ApiError, *, headers: dict | None = None) -> JSONResponse:
    return JSONResponse(
        status_code=error.status,
        content={
            "error": {
                "code": error.code,
                "message": error.message,
                "details": error.details,
            }
        },
        headers=headers,
    )


async def handle_api_error(_request: Request, error: ApiError) -> JSONResponse:
    return error_response(error)


async def handle_validation(
    _request: Request, error: RequestValidationError
) -> JSONResponse:
    details = {}
    for item in error.errors():
        location = item["loc"]
        if (
            location
            and location[0] == "body"
            and (len(location) == 1 or item["type"] == "json_invalid")
        ):
            details = {"fields": ["body"]}
            break
    return error_response(
        ApiError(422, "VALIDATION_ERROR", "请求字段或请求体无效。", details)
    )


async def handle_http_error(_request: Request, error: HTTPException) -> JSONResponse:
    return error_response(
        ApiError(error.status_code, "HTTP_ERROR", str(error.detail)),
        headers=error.headers,
    )


async def handle_server_error(_request: Request, _error: Exception) -> JSONResponse:
    # Starlette still re-raises the original exception for server logging.
    return error_response(ApiError(500, "INTERNAL_ERROR", "服务暂时无法完成请求。"))


def install_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ApiError, handle_api_error)
    app.add_exception_handler(RequestValidationError, handle_validation)
    app.add_exception_handler(HTTPException, handle_http_error)
    app.add_exception_handler(Exception, handle_server_error)
