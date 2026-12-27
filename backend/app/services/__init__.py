"""Domain and verification services."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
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


def __getattr__(name: str) -> Any:
    if name in __all__:
        from app.services import company_resolver

        return getattr(company_resolver, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
