"""Offline provider backed by bundled sample groups. Used for tests, demos and agent wiring
before any real API key exists. All sample groups are fictional and keyed `sample-*`."""

from __future__ import annotations

import json
from functools import lru_cache
from importlib import resources
from typing import Any

from community_scout.models import Community, CostLine, SearchQuery
from community_scout.providers.base import ProviderContext, SearchResult


@lru_cache(maxsize=1)
def _sample_rows() -> tuple[dict[str, Any], ...]:
    raw = resources.files("community_scout.providers").joinpath("sample_data/facebook_groups.json")
    return tuple(json.loads(raw.read_text(encoding="utf-8")))


def _to_community(row: dict[str, Any], provider: str, query: str | None) -> Community:
    return Community(
        key=row["key"],
        name=row["name"],
        url=f"https://www.facebook.com/groups/{row['key']}/",
        description=row.get("description"),
        member_count=row.get("member_count"),
        posts_per_day=row.get("posts_per_day"),
        privacy=row.get("privacy", "unknown"),
        locations=row.get("locations", []),
        source_provider=provider,
        source_query=query,
        details_included=True,
    )


def _matches(row: dict[str, Any], query: SearchQuery) -> bool:
    text = f"{row['name']} {row.get('description', '')}".lower()
    words = [w for w in query.term.lower().split() if len(w) > 3]
    return any(w in text for w in words)


class FakeProvider:
    name = "fake"
    env_var: str | None = None

    def __init__(self, ctx: ProviderContext) -> None:
        self.ctx = ctx

    def is_configured(self) -> bool:
        return True

    def estimate_cost(self, queries: list[SearchQuery], max_items: int) -> CostLine:
        return CostLine(
            provider=self.name,
            role="discovery",
            requests=len(queries),
            billable_units=max_items,
            unit="group",
            usd_low=0.0,
            usd_high=0.0,
            free_allowance="offline sample data",
        )

    def search(
        self,
        queries: list[SearchQuery],
        *,
        max_items: int,
        min_members: int | None = None,
    ) -> SearchResult:
        result = SearchResult(requests_made=len(queries))
        seen: set[str] = set()
        for query in queries:
            for row in _sample_rows():
                if row["key"] in seen or not _matches(row, query):
                    continue
                if min_members and (row.get("member_count") or 0) < min_members:
                    continue
                seen.add(row["key"])
                result.communities.append(_to_community(row, self.name, query.text))
                if len(result.communities) >= max_items:
                    return result
        return result


class FakeEnricher:
    name = "fake"
    env_var: str | None = None

    def __init__(self, ctx: ProviderContext) -> None:
        self.ctx = ctx

    def is_configured(self) -> bool:
        return True

    def estimate_cost(self, count: int) -> CostLine:
        return CostLine(
            provider=self.name,
            role="enrichment",
            requests=count,
            billable_units=count,
            unit="group",
            usd_low=0.0,
            usd_high=0.0,
            free_allowance="offline sample data",
        )

    def enrich(self, communities: list[Community]) -> SearchResult:
        enriched = [
            c.model_copy(update={"details_included": True, "enriched_by": self.name})
            for c in communities
        ]
        return SearchResult(communities=enriched, requests_made=len(communities))
