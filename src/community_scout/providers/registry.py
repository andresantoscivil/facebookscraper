"""Provider registry. To add a provider, implement the protocol in `base.py` and register
its factory here (see docs/PROVIDERS.md)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from community_scout.config import Settings
from community_scout.http import HttpClient
from community_scout.providers.apify import ApifyProvider
from community_scout.providers.base import (
    DiscoveryProvider,
    EnrichmentProvider,
    ProviderContext,
)
from community_scout.providers.brave import BraveProvider
from community_scout.providers.fake import FakeEnricher, FakeProvider
from community_scout.providers.scrapecreators import ScrapeCreatorsEnricher
from community_scout.providers.serpapi import SerpApiProvider

DISCOVERY: dict[str, Callable[[ProviderContext], DiscoveryProvider]] = {
    "apify": ApifyProvider,
    "serpapi": SerpApiProvider,
    "brave": BraveProvider,
    "fake": FakeProvider,
}

ENRICHERS: dict[str, Callable[[ProviderContext], EnrichmentProvider]] = {
    "scrapecreators": ScrapeCreatorsEnricher,
    "fake": FakeEnricher,
}

# Provider name -> attribute on `Secrets` holding its key.
SECRET_FIELDS = {
    "apify": "apify_token",
    "serpapi": "serpapi_api_key",
    "brave": "brave_search_api_key",
    "scrapecreators": "scrapecreators_api_key",
}

DESCRIPTIONS = {
    "apify": "Apify actor: finds groups and reads exact members/activity (per-group billing)",
    "serpapi": "SerpApi Google search on facebook.com/groups (per-search billing)",
    "brave": "Brave Search API on facebook.com/groups (per-search billing)",
    "scrapecreators": "ScrapeCreators group About data: exact members/activity (1 credit/group)",
    "fake": "Offline sample data, no key needed",
}


def _context(name: str, settings: Settings, http: HttpClient | None) -> ProviderContext:
    secret_field = SECRET_FIELDS.get(name)
    api_key = getattr(settings.secrets, secret_field) if secret_field else None
    return ProviderContext(
        name=name,
        http=http or HttpClient(settings.app.http.timeout_seconds, settings.app.http.max_retries),
        api_key=api_key or None,
        options=settings.app.provider_options(name),
        pricing=settings.app.pricing_for(name),
    )


def create_discovery(
    name: str, settings: Settings, http: HttpClient | None = None
) -> DiscoveryProvider:
    if name not in DISCOVERY:
        raise ValueError(f"Unknown discovery provider '{name}'. Options: {sorted(DISCOVERY)}")
    return DISCOVERY[name](_context(name, settings, http))


def create_enricher(
    name: str | None, settings: Settings, http: HttpClient | None = None
) -> EnrichmentProvider | None:
    if not name or name == "none":
        return None
    if name not in ENRICHERS:
        raise ValueError(f"Unknown enricher '{name}'. Options: {sorted(ENRICHERS)} or 'none'")
    return ENRICHERS[name](_context(name, settings, http))


def provider_status(settings: Settings) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for role, registry in (("discovery", DISCOVERY), ("enrichment", ENRICHERS)):
        for name in registry:
            secret_field = SECRET_FIELDS.get(name)
            configured = name == "fake" or bool(
                secret_field and getattr(settings.secrets, secret_field)
            )
            active = settings.app.provider if role == "discovery" else settings.app.enricher
            rows.append(
                {
                    "name": name,
                    "role": role,
                    "configured": configured,
                    "active": name == active,
                    "env_var": secret_field.upper() if secret_field else None,
                    "description": DESCRIPTIONS.get(name, ""),
                }
            )
    return rows
