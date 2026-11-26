"""Every API error has the same shape: {"error": "code", "message": "text"}."""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException


class ApiError(Exception):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def not_found(resource: str) -> ApiError:
    return ApiError(404, "not_found", f"{resource} not found")


def _body(code: str, message: str) -> dict[str, str]:
    return {"error": code, "message": message}


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    def handle_api_error(_: Request, error: ApiError) -> JSONResponse:
        return JSONResponse(_body(error.code, error.message), status_code=error.status_code)

    @app.exception_handler(HTTPException)
    def handle_http_error(_: Request, error: HTTPException) -> JSONResponse:
        return JSONResponse(_body("http_error", str(error.detail)), status_code=error.status_code)

    @app.exception_handler(RequestValidationError)
    def handle_validation_error(_: Request, error: RequestValidationError) -> JSONResponse:
        # Only field locations are returned: echoing input could repeat patient data.
        fields = ", ".join(".".join(str(part) for part in issue["loc"]) for issue in error.errors())
        return JSONResponse(_body("validation_error", f"Invalid: {fields}"), status_code=422)
