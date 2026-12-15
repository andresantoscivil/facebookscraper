"""SerpApi provider: Google results for `site:facebook.com/groups <term>`."""

from __future__ import annotations

from typing import Any

from community_scout.http import HttpError
from community_scout.models import CostLine, SearchQuery
from community_scout.providers.base import ProviderContext, ProviderError, SearchResult
from community_scout.providers.web_search import (
    estimate_search_cost,
    result_to_community,
    search_text,
)

API_URL = "https://serpapi.com/search.json"


class SerpApiProvider:
    name = "serpapi"
    env_var = "SERPAPI_API_KEY"

    def __init__(self, ctx: ProviderContext) -> None:
        self.ctx = ctx
        self.engine = str(ctx.options.get("engine", "google"))
        self.pages_per_query = int(ctx.options.get("pages_per_query", 1))
        self.country = str(ctx.options.get("country", "us"))
        self.language = str(ctx.options.get("language", "en"))

    def is_configured(self) -> bool:
        return bool(self.ctx.api_key)

    def estimate_cost(self, queries: list[SearchQuery], max_items: int) -> CostLine:
        free = self.ctx.pricing.get("free_monthly_requests", 250)
        return estimate_search_cost(
            self.ctx, queries, self.pages_per_query, f"{free} searches free every month"
        )

    def search(
        self,
        queries: list[SearchQuery],
        *,
        max_items: int,
        min_members: int | None = None,
    ) -> SearchResult:
        api_key = self.ctx.require_key(self.env_var)
        result = SearchResult()
        seen: set[str] = set()
        for query in queries:
            for page in range(self.pages_per_query):
                if len(seen) >= max_items:
                    return result
                params: dict[str, Any] = {
                    "engine": self.engine,
                    "q": search_text(query),
                    "gl": self.country,
                    "hl": self.language,
                    "start": page * 10,
                    "api_key": api_key,
                }
                try:
                    data = self.ctx.http.get_json(API_URL, params=params)
                except HttpError as exc:
                    if exc.status_code in (401, 403):
                        raise ProviderError(f"SerpApi rejected the API key: {exc}") from exc
                    result.warnings.append(f"SerpApi '{query.text}' page {page}: {exc}")
                    continue
                result.requests_made += 1
                if data.get("error"):
                    result.warnings.append(f"SerpApi '{query.text}': {data['error']}")
                    break
                organic = data.get("organic_results") or []
                for item in organic:
                    snippet = " ".join(
                        [
                            str(item.get("snippet") or ""),
                            *[
                                str(x)
                                for x in (item.get("rich_snippet") or {})
                                .get("top", {})
                                .get("extensions", [])
                            ],
                        ]
                    )
                    community = result_to_community(
                        title=str(item.get("title") or ""),
                        url=str(item.get("link") or ""),
                        snippet=snippet,
                        provider=self.name,
                        query=query,
                    )
                    if community and community.key not in seen:
                        seen.add(community.key)
                        result.communities.append(community)
                if len(organic) < 10:
                    break
        return result
