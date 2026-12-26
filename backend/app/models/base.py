"""Declarative base, naming conventions, and canonical status constants."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

NAMING_CONVENTION: dict[str, str] = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

JOB_USER_STATUSES: tuple[str, ...] = (
    "new",
    "reviewing",
    "saved",
    "applied",
    "interview",
    "offer",
    "dismissed",
)

BRIEFING_STATUSES: tuple[str, ...] = (
    "verified",
    "partial_warning",
    "insufficient_evidence",
    "unreliable_low_evidence",
    "failed",
)

TASK_STATUSES: tuple[str, ...] = (
    "queued",
    "running",
    "cancelling",
    "cancelled",
    "completed",
    "failed",
    "dead",
)


def utc_now() -> datetime:
    """Return current UTC datetime with tzinfo."""
    return datetime.now(UTC)


def new_uuid() -> str:
    """Return a new UUID4 string."""
    return str(uuid4())


class Base(DeclarativeBase):
    """Base ORM class for all JobBrief AI models."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)
