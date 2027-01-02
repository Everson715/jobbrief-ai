"""Opt-in Tier 2 Playwright collectors package (isolated from Tier 1 default_registry)."""

from app.collectors.base import CollectorRegistry
from app.collectors.tier2_optin.base import BaseTier2Collector
from app.collectors.tier2_optin.browser import (
    BrowserFetchResult,
    PlaywrightIsolatedFetcher,
    build_sanitized_browser_env,
    is_anti_bot_or_login_wall,
    validate_browser_request_url,
)
from app.collectors.tier2_optin.glassdoor import GlassdoorCollector
from app.collectors.tier2_optin.indeed import IndeedCollector
from app.collectors.tier2_optin.wellfound import WellfoundCollector

tier2_registry = CollectorRegistry()
tier2_registry.register(WellfoundCollector)
tier2_registry.register(IndeedCollector)
tier2_registry.register(GlassdoorCollector)

__all__ = [
    "BaseTier2Collector",
    "BrowserFetchResult",
    "GlassdoorCollector",
    "IndeedCollector",
    "PlaywrightIsolatedFetcher",
    "WellfoundCollector",
    "build_sanitized_browser_env",
    "is_anti_bot_or_login_wall",
    "tier2_registry",
    "validate_browser_request_url",
]
