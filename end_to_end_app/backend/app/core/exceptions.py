from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class ModelUnavailableError(Exception):
    pass


class ApiError(Exception):
    def __init__(self, *, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


async def api_error_handler(
    request: Request,
    exc: ApiError,
):
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "code": exc.code,
                "message": exc.message,
                "request_id": getattr(
                    request.state,
                    "request_id",
                    None,
                ),
            }
        },
    )


async def model_unavailable_handler(
    request: Request,
    exc: ModelUnavailableError,
):
    return JSONResponse(
        status_code=503,
        content={
            "error": {
                "code": "MODEL_UNAVAILABLE",
                "message": (
                    "No authorized approved model "
                    "is available."
                ),
                "request_id": getattr(
                    request.state,
                    "request_id",
                    None,
                ),
            }
        },
    )


async def validation_error_handler(
    request: Request,
    exc: RequestValidationError,
):
    return JSONResponse(
        status_code=422,
        content={
            "error": {
                "code": "VALIDATION_ERROR",
                "message": "Invalid request data.",
                "request_id": getattr(
                    request.state,
                    "request_id",
                    None,
                ),
            }
        },
    )


async def internal_error_handler(
    request: Request,
    exc: Exception,
):
    request_id = getattr(
        request.state,
        "request_id",
        None,
    )

    headers = (
        {"X-Request-ID": request_id}
        if request_id
        else {}
    )

    return JSONResponse(
        status_code=500,
        headers=headers,
        content={
            "error": {
                "code": "INTERNAL_ERROR",
                "message": (
                    "An unexpected server error occurred."
                ),
                "request_id": request_id,
            }
        },
    )
