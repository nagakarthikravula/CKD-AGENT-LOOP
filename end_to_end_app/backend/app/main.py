# from fastapi import FastAPI
# from fastapi.middleware.cors import CORSMiddleware

# from app.api.routes.health import router as health_router


# app = FastAPI(
#     title="Jatayuu - CKD API",
#     description=(
#         "Synthetic-data CKD research prototype. "
#         "Not intended for clinical use."
#     ),
#     version="0.1.0",
# )

# app.add_middleware(
#     CORSMiddleware,
#     allow_origins=[
#         "http://localhost:5173",
#         "http://127.0.0.1:5173",
#     ],
#     allow_credentials=False,
#     allow_methods=["GET"],
#     allow_headers=["Accept", "Content-Type"],
# )

# app.include_router(health_router, prefix="/api")


# @app.get("/")
# def root():
#     return {
#         "application": "Jatayuu - CKD",
#         "message": "Backend is running",
#         "documentation": "/docs",
#     }


import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import api_router
from app.core.config import settings
from app.core.exceptions import (
    ApiError,
    ModelUnavailableError,
    api_error_handler,
    model_unavailable_handler,
    validation_error_handler,
    internal_error_handler,
)
from app.core.logging import configure_logging
from app.core.middleware import (
    request_tracking_middleware,
)
from app.database.session import dispose_engine
from app.research_model.evaluator import get_bundle_health


logger = logging.getLogger("jatayuu.lifecycle")


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()

    logger.info("Application startup")
    bundle_health = get_bundle_health()
    logger.info(
        "Verified published research bundle (%s)",
        bundle_health["published_bundle_sha256"][:12],
    )
    logger.info("Prediction service disabled")

    yield

    dispose_engine()
    logger.info("Application shutdown")


app = FastAPI(
    title="Jatayuu - CKD API",
    description=(
        "Synthetic-data CKD research prototype. "
        "Not intended for clinical use."
    ),
    version=settings.app_version,
    lifespan=lifespan,
    debug=False,
)


app.middleware("http")(
    request_tracking_middleware
)


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Accept", "Content-Type", "X-CSRF-Token"],
    expose_headers=["X-Request-ID"],
)


app.add_exception_handler(
    ApiError,
    api_error_handler,
)

app.add_exception_handler(
    ModelUnavailableError,
    model_unavailable_handler,
)

app.add_exception_handler(
    RequestValidationError,
    validation_error_handler,
)

app.add_exception_handler(
    Exception,
    internal_error_handler,
)


# Preserve existing frontend compatibility.
app.include_router(
    api_router,
    prefix="/api",
)

# Versioned API for future development.
app.include_router(
    api_router,
    prefix="/api/v1",
)


@app.get("/")
def root():
    return {
        "application": settings.app_name,
        "message": "Backend is running",
        "documentation": "/docs",
    }
