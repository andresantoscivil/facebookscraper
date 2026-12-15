from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, Field

from community_scout.http import HttpClient
from community_scout.models import Community, CostLine, SearchQuery


class ProviderError(RuntimeError):
    """A provider call failed. Messages never include API keys."""


class MissingCredentialsError(ProviderError):
    def __init__(self, provider: str, env_var: str) -> None:
        super().__init__(f"Provider '{provider}' needs {env_var}. Add it to your .env file.")
        self.provider = provider
        self.env_var = env_var


class SearchResult(BaseModel):
    communities: list[Community] = Field(default_factory=list)
    requests_made: int = 0
    warnings: list[str] = Field(default_factory=list)


@dataclass
class ProviderContext:
    """Everything a provider needs, so providers never read global state."""

    name: str
    http: HttpClient
    api_key: str | None = None
    options: dict[str, Any] = field(default_factory=dict)
    pricing: dict[str, Any] = field(default_factory=dict)

    def price(self, key: str) -> tuple[float, float]:
        entry = self.pricing.get(key) or {}
        return float(entry.get("low", 0.0)), float(entry.get("high", 0.0))

    def require_key(self, env_var: str) -> str:
        if not self.api_key:
            raise MissingCredentialsError(self.name, env_var)
        return self.api_key


@runtime_checkable
class DiscoveryProvider(Protocol):
    """Finds candidate groups for a list of search queries."""

    @property
    def name(self) -> str: ...

    @property
    def env_var(self) -> str | None: ...

    def is_configured(self) -> bool: ...

    def estimate_cost(self, queries: list[SearchQuery], max_items: int) -> CostLine: ...

    def search(
        self,
        queries: list[SearchQuery],
        *,
        max_items: int,
        min_members: int | None = None,
    ) -> SearchResult: ...


@runtime_checkable
class EnrichmentProvider(Protocol):
    """Fills exact member counts and activity for groups found by a discovery provider."""

    @property
    def name(self) -> str: ...

    @property
    def env_var(self) -> str | None: ...

    def is_configured(self) -> bool: ...

    def estimate_cost(self, count: int) -> CostLine: ...

    def enrich(self, communities: list[Community]) -> SearchResult: ...
