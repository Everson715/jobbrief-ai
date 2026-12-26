"""Domain and verification services."""

from app.services.company_resolver import (
    CompanyResolver,
    MergeResult,
    extract_canonical_domain,
    normalize_company_slug,
)

__all__ = [
    "CompanyResolver",
    "MergeResult",
    "extract_canonical_domain",
    "normalize_company_slug",
]
