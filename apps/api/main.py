"""FastAPI application entry point."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from apps.api.routes import auth, files, health, jobs, operations, uploads
from apps.api.security import RateLimit, SecurityHeaders
from core.config import get_settings
from core.errors import KonvertError
from core.registry import load_plugins
from core.storage import LocalStorage

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    LocalStorage(get_settings().data_dir)  # creates directories
    load_plugins()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    debug = get_settings().enable_debug_plugins
    # The interactive docs need scripts the CSP forbids and reveal the API surface: debug only.
    app = FastAPI(
        title="KONVERT API",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs" if debug else None,
        redoc_url=None,
        openapi_url="/openapi.json" if debug else None,
    )

    # Order: last added runs first. CORS must wrap everything so errors carry its headers.
    app.add_middleware(SecurityHeaders)
    app.add_middleware(RateLimit)
    if settings.cors_origin_list:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origin_list,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "DELETE"],
            allow_headers=["Content-Type"],
        )

    @app.exception_handler(KonvertError)
    async def _domain_error(_req: Request, exc: KonvertError) -> JSONResponse:
        return JSONResponse({"detail": exc.user_message}, status_code=exc.status_code)

    for module in (health, auth, operations, uploads, files, jobs):
        app.include_router(module.router, prefix="/api")
    return app


app = create_app()
