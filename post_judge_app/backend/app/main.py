from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes.health import router as health_router


app = FastAPI(
    title="Jatayuu - CKD API",
    description=(
        "Synthetic-data CKD research prototype. "
        "Not intended for clinical use."
    ),
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=False,
    allow_methods=["GET"],
    allow_headers=["Accept", "Content-Type"],
)

app.include_router(health_router, prefix="/api")


@app.get("/")
def root():
    return {
        "application": "Jatayuu - CKD",
        "message": "Backend is running",
        "documentation": "/docs",
    }
