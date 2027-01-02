"""JobBrief AI structured job collectors package (Issues #13, #22)."""

from app.collectors.ashby import AshbyCollector
from app.collectors.base import (
    BaseJobCollector,
    BoardConfig,
    CollectedJob,
    CollectionResult,
    CollectorError,
    CollectorHttpError,
    CollectorParseError,
    CollectorRegistry,
    CollectorStatus,
    RemoteType,
    clean_description,
    humanize_token,
    infer_remote_type,
    infer_seniority,
    parse_timestamp,
    validate_board_token,
)
from app.collectors.greenhouse import GreenhouseCollector
from app.collectors.lever import LeverCollector
from app.collectors.recruitee import RecruiteeCollector
from app.collectors.smartrecruiters import SmartRecruitersCollector
from app.collectors.workable import WorkableCollector

default_registry = CollectorRegistry()
default_registry.register(GreenhouseCollector)
default_registry.register(LeverCollector)
default_registry.register(AshbyCollector)
default_registry.register(WorkableCollector)
default_registry.register(SmartRecruitersCollector)
default_registry.register(RecruiteeCollector)

__all__ = [
    "AshbyCollector",
    "BaseJobCollector",
    "BoardConfig",
    "CollectedJob",
    "CollectionResult",
    "CollectorError",
    "CollectorHttpError",
    "CollectorParseError",
    "CollectorRegistry",
    "CollectorStatus",
    "GreenhouseCollector",
    "LeverCollector",
    "RecruiteeCollector",
    "RemoteType",
    "SmartRecruitersCollector",
    "WorkableCollector",
    "clean_description",
    "default_registry",
    "humanize_token",
    "infer_remote_type",
    "infer_seniority",
    "parse_timestamp",
    "validate_board_token",
]
