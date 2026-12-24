import logging
from time import perf_counter
from uuid import uuid4

from fastapi import Request


logger = logging.getLogger("jatayuu.requests")


async def request_tracking_middleware(
    request: Request,
    call_next,
):
    request_id = str(uuid4())
    request.state.request_id = request_id

    started = perf_counter()

    try:
        response = await call_next(request)
    except Exception:
        logger.error(
            "Request failed",
            extra={
                "request_id": request_id,
                "method": request.method,
                "status_code": 500,
                "duration_ms": round(
                    (perf_counter() - started) * 1000,
                    2,
                ),
            },
        )
        raise

    duration_ms = round(
        (perf_counter() - started) * 1000,
        2,
    )

    response.headers["X-Request-ID"] = request_id

    logger.info(
        "Request completed",
        extra={
            "request_id": request_id,
            "method": request.method,
            "status_code": response.status_code,
            "duration_ms": duration_ms,
        },
    )

    return response
