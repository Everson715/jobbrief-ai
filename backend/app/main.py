"""FastAPI entrypoint for JobBrief AI local API (127.0.0.1:8000 by default)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import AsyncEngine

from app.api.v1 import api_v1_router
from app.config import Settings, get_settings
from app.db.session import create_app_engine, create_session_factory
from app.security import LocalSecurityMiddleware


def create_app(
    settings: Settings | None = None,
    engine: AsyncEngine | None = None,
) -> FastAPI:
    """Create and configure the JobBrief AI FastAPI application."""
    resolved_settings = settings or get_settings()
    owns_engine = engine is None

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI) -> AsyncIterator[None]:
        if owns_engine:
            created_engine = create_app_engine(resolved_settings.database_path)
            app_instance.state.engine = created_engine
            app_instance.state.session_factory = create_session_factory(created_engine)
        try:
            yield
        finally:
            if owns_engine and getattr(app_instance.state, "engine", None) is not None:
                await app_instance.state.engine.dispose()

    application = FastAPI(
        title="JobBrief AI API",
        version="0.1.0",
        lifespan=lifespan,
    )
    application.state.settings = resolved_settings
    if engine is not None:
        application.state.engine = engine
        application.state.session_factory = create_session_factory(engine)

    # CORSMiddleware is added first; LocalSecurityMiddleware is added second so it wraps
    # CORSMiddleware as the outermost ASGI layer and enforces Host validation first.
    application.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.allowed_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Last-Event-ID"],
    )
    application.add_middleware(
        LocalSecurityMiddleware,
        allowed_hosts=resolved_settings.allowed_hosts,
        allowed_origins=resolved_settings.allowed_origins,
    )

    @application.get("/health", tags=["health"])
    async def healthcheck() -> dict[str, str]:
        return {"status": "ok"}

    application.include_router(api_v1_router, prefix="/api/v1")
    return application


app = create_app()

if __name__ == "__main__":
    cfg = get_settings()
    uvicorn.run(
        "app.main:app",
        host=cfg.api_bind_host,
        port=cfg.api_port,
        reload=False,
    )
