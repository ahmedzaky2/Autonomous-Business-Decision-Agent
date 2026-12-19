from __future__ import annotations

import logging

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.auth_routes import router as auth_router
from app.api.routes import router
from app.api.task_routes import router as task_router, seed_templates
from app.auth import enforce_request_auth
from app.config import get_settings
from app.logging_config import configure_logging
from app.startup import ConfigurationError, check_startup_configuration

configure_logging()
logger = logging.getLogger(__name__)
settings = get_settings()

app = FastAPI(title=settings.app_name, version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list or ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(auth_router)
app.include_router(router)
app.include_router(task_router)


@app.middleware("http")
async def authenticate_api_requests(request: Request, call_next):
    try:
        enforce_request_auth(request)
    except HTTPException as exc:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
    return await call_next(request)


@app.on_event("startup")
def on_startup() -> None:
    try:
        report = check_startup_configuration(settings)
        seed_templates()
        logger.info("Startup configuration: %s", {k: v for k, v in report.items() if k != "api_key"})
    except ConfigurationError as exc:
        logger.error("Startup configuration check failed: %s", exc)
        raise


@app.get("/")
def root() -> dict[str, str]:
    return {
        "name": settings.app_name,
        "docs": "/docs",
        "health": "/api/v1/health",
    }
