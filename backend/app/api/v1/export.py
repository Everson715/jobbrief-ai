"""Local backup export endpoint (/api/v1/export) supporting JSON bundle and online SQLite."""

from __future__ import annotations

import asyncio
import json
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Body, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AppSettings, DbSession
from app.api.v1.schemas import ExportFormat, ExportRequest
from app.config import Settings
from app.db.sqlite_queue import run_online_backup
from app.models import (
    AppSetting,
    CandidateProfile,
    Company,
    CompanyBoard,
    CompanyBriefing,
    ImportTask,
    Job,
    JobEvaluation,
    JobSource,
    JobStatusHistory,
    utc_now,
)

router = APIRouter(prefix="/export", tags=["export"])

_PRIVACY_WARNING_TEXT = (
    "This backup contains unencrypted personal data (raw_resume_text, profile, notes). "
    "Store it securely."
)

_EXPORT_TABLES: list[tuple[str, type[Any]]] = [
    ("candidate_profiles", CandidateProfile),
    ("companies", Company),
    ("company_boards", CompanyBoard),
    ("company_briefings", CompanyBriefing),
    ("jobs", Job),
    ("job_sources", JobSource),
    ("job_evaluations", JobEvaluation),
    ("job_status_history", JobStatusHistory),
    ("import_tasks", ImportTask),
    ("app_settings", AppSetting),
]


def _serialize_row(obj: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for col in obj.__table__.columns:
        val = getattr(obj, col.name)
        if isinstance(val, datetime):
            val = val.isoformat()
        out[col.name] = val
    return out


async def _perform_export(
    fmt: ExportFormat,
    session: AsyncSession,
    settings: Settings,
) -> Response:
    if fmt == "sqlite":
        if str(settings.database_path) == ":memory:":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot perform online SQLite backup for :memory: database",
            )
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
            tmp_path = Path(tmp.name)
        try:
            await asyncio.to_thread(run_online_backup, settings.database_path, tmp_path)
            payload = await asyncio.to_thread(tmp_path.read_bytes)
        finally:
            tmp_path.unlink(missing_ok=True)

        return Response(
            content=payload,
            media_type="application/vnd.sqlite3",
            headers={
                "Content-Disposition": 'attachment; filename="jobbrief-backup.db"',
                "X-JobBrief-Privacy-Warning": "unencrypted-local-backup",
            },
        )

    tables_data: dict[str, list[dict[str, Any]]] = {}
    for table_name, model in _EXPORT_TABLES:
        rows = (await session.execute(select(model))).scalars().all()
        tables_data[table_name] = [_serialize_row(row) for row in rows]

    bundle = {
        "exported_at": utc_now().isoformat(),
        "unencrypted_pii_warning": _PRIVACY_WARNING_TEXT,
        "tables": tables_data,
    }
    return Response(
        content=json.dumps(bundle, ensure_ascii=False, indent=2),
        media_type="application/json",
        headers={
            "Content-Disposition": 'attachment; filename="jobbrief-backup.json"',
            "X-JobBrief-Privacy-Warning": "unencrypted-local-backup",
        },
    )


@router.post("")
async def export_backup_post(
    session: DbSession,
    settings: AppSettings,
    payload: Annotated[ExportRequest | None, Body()] = None,
) -> Response:
    resolved = payload or ExportRequest()
    return await _perform_export(resolved.format, session, settings)


@router.get("")
async def export_backup_get(
    session: DbSession,
    settings: AppSettings,
    format: Annotated[ExportFormat, Query()] = "json",
) -> Response:
    return await _perform_export(format, session, settings)
