from contextlib import asynccontextmanager
from typing import AsyncGenerator

import structlog
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.core.config import get_settings
from app.core.exceptions import AppError
from app.core.logging import configure_logging

settings = get_settings()
configure_logging(log_level=settings.log_level, json_logs=settings.environment != "development")

logger = structlog.get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    logger.info("app.startup", environment=settings.environment)
    yield
    logger.info("app.shutdown")


app = FastAPI(
    title="YouTube Shorts AI Pipeline",
    version="0.1.0",
    lifespan=lifespan,
    docs_url="/docs" if settings.debug else None,
    redoc_url=None,
)


@app.exception_handler(AppError)
async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    logger.warning("app.error", code=exc.code, message=str(exc), path=request.url.path)
    return JSONResponse(status_code=400, content={"error": exc.code, "message": str(exc)})


from app.api.v1.routers import jobs

app.include_router(jobs.router, prefix="/api/v1")


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "version": "0.1.0"}
