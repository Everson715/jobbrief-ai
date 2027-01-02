"""API v1 root router combining all core resource routers."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import companies, export, jobs, profile, runs, sources, tasks

api_v1_router = APIRouter()
api_v1_router.include_router(profile.router)
api_v1_router.include_router(jobs.router)
api_v1_router.include_router(companies.router)
api_v1_router.include_router(sources.router)
api_v1_router.include_router(tasks.router)
api_v1_router.include_router(runs.router)
api_v1_router.include_router(export.router)
