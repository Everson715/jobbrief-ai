"""FastAPI dependency injection helpers for Settings, AsyncEngine, and AsyncSession."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.config import Settings


def get_app_settings(request: Request) -> Settings:
    """Return the application Settings instance attached to app.state."""
    return request.app.state.settings


def get_engine(request: Request) -> AsyncEngine:
    """Return the AsyncEngine attached to app.state."""
    return request.app.state.engine


async def get_db_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Yield a short-lived AsyncSession from the app's session factory."""
    session_factory = request.app.state.session_factory
    async with session_factory() as session:
        yield session


AppSettings = Annotated[Settings, Depends(get_app_settings)]
AppEngine = Annotated[AsyncEngine, Depends(get_engine)]
DbSession = Annotated[AsyncSession, Depends(get_db_session)]
