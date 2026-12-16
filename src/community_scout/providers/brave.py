"""Brave Search API provider: web results for `site:facebook.com/groups <term>`."""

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

API_URL = "https://api.search.brave.com/res/v1/web/search"


class BraveProvider:
    name = "brave"
    env_var = "BRAVE_SEARCH_API_KEY"

    def __init__(self, ctx: ProviderContext) -> None:
        self.ctx = ctx
        self.results_per_page = min(20, int(ctx.options.get("results_per_page", 20)))
        self.pages_per_query = min(10, int(ctx.options.get("pages_per_query", 1)))
        self.country = str(ctx.options.get("country", "US"))
        self.language = str(ctx.options.get("language", "en"))

    def is_configured(self) -> bool:
        return bool(self.ctx.api_key)

    def estimate_cost(self, queries: list[SearchQuery], max_items: int) -> CostLine:
        return estimate_search_cost(
            self.ctx, queries, self.pages_per_query, "$5 free every month (~1,000 searches)"
        )

    def search(
        self,
        queries: list[SearchQuery],
        *,
        max_items: int,
        min_members: int | None = None,
    ) -> SearchResult:
        api_key = self.ctx.require_key(self.env_var)
        headers = {"X-Subscription-Token": api_key, "Accept": "application/json"}
        result = SearchResult()
        seen: set[str] = set()
        for query in queries:
            for page in range(self.pages_per_query):
                if len(seen) >= max_items:
                    return result
                params: dict[str, Any] = {
                    "q": search_text(query),
                    "country": self.country,
                    "search_lang": self.language,
                    "count": self.results_per_page,
                    "offset": page,
                }
                try:
                    data = self.ctx.http.get_json(API_URL, headers=headers, params=params)
                except HttpError as exc:
                    if exc.status_code in (401, 403):
                        raise ProviderError(f"Brave rejected the API key: {exc}") from exc
                    result.warnings.append(f"Brave '{query.text}' page {page}: {exc}")
                    continue
                result.requests_made += 1
                items = (data.get("web") or {}).get("results") or []
                for item in items:
                    snippet = " ".join(
                        [
                            str(item.get("description") or ""),
                            *map(str, item.get("extra_snippets") or []),
                        ]
                    )
                    community = result_to_community(
                        title=str(item.get("title") or ""),
                        url=str(item.get("url") or ""),
                        snippet=snippet,
                        provider=self.name,
                        query=query,
                    )
                    if community and community.key not in seen:
                        seen.add(community.key)
                        result.communities.append(community)
                more = (data.get("query") or {}).get("more_results_available", False)
                if not more:
                    break
        return result
