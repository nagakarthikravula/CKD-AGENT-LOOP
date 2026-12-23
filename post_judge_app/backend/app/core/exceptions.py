from fastapi import Request
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError


class ModelUnavailableError(Exception):
    pass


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
