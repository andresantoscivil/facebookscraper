"""ScrapeCreators enricher: reads each group's public About data (1 credit per group)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any

from community_scout.http import HttpError
from community_scout.models import Community, CostLine
from community_scout.parsing import parse_privacy, to_int
from community_scout.providers.base import ProviderContext, ProviderError, SearchResult

API_URL = "https://api.scrapecreators.com/v1/facebook/group"


class ScrapeCreatorsEnricher:
    name = "scrapecreators"
    env_var = "SCRAPECREATORS_API_KEY"

    def __init__(self, ctx: ProviderContext) -> None:
        self.ctx = ctx
        self.concurrency = max(1, int(ctx.options.get("concurrency", 4)))

    def is_configured(self) -> bool:
        return bool(self.ctx.api_key)

    def estimate_cost(self, count: int) -> CostLine:
        low, high = self.ctx.price("per_request")
        free = self.ctx.pricing.get("free_one_time_requests", 100)
        return CostLine(
            provider=self.name,
            role="enrichment",
            requests=count,
            billable_units=count,
            unit="group",
            usd_low=round(count * low, 4),
            usd_high=round(count * high, 4),
            free_allowance=f"{free} free credits once",
        )

    def enrich(self, communities: list[Community]) -> SearchResult:
        api_key = self.ctx.require_key(self.env_var)
        headers = {"x-api-key": api_key}
        result = SearchResult()

        def fetch(community: Community) -> tuple[Community, dict[str, Any] | None, str | None]:
            params = (
                {"group_id": community.group_id} if community.group_id else {"url": community.url}
            )
            try:
                return (
                    community,
                    self.ctx.http.get_json(API_URL, headers=headers, params=params),
                    None,
                )
            except HttpError as exc:
                if exc.status_code == 401:
                    raise ProviderError(f"ScrapeCreators rejected the API key: {exc}") from exc
                return community, None, f"{community.url}: {exc}"

        with ThreadPoolExecutor(max_workers=self.concurrency) as pool:
            for community, data, error in pool.map(fetch, communities):
                result.requests_made += 1
                if error or not data or data.get("success") is False:
                    result.warnings.append(error or f"{community.url}: no data returned")
                    result.communities.append(community)
                    continue
                result.communities.append(self.merge(community, data))
        return result

    def merge(self, community: Community, data: dict[str, Any]) -> Community:
        activity = data.get("activity") or {}
        posts_last_month = to_int(activity.get("posts_last_month"))
        posts_last_day = to_int(activity.get("posts_last_day"))
        posts_per_day: float | None = community.posts_per_day
        if posts_last_month is not None:
            posts_per_day = round(posts_last_month / 30, 3)
        elif posts_last_day is not None:
            posts_per_day = float(posts_last_day)
        privacy = parse_privacy((data.get("privacy") or {}).get("label"))
        return community.model_copy(
            update={
                "name": data.get("name") or community.name,
                "group_id": str(data["id"]) if data.get("id") else community.group_id,
                "description": data.get("description") or community.description,
                "member_count": to_int(data.get("member_count")) or community.member_count,
                "posts_per_day": posts_per_day,
                "posts_last_month": posts_last_month,
                "privacy": privacy if privacy != "unknown" else community.privacy,
                "categories": [c.get("name", "") for c in data.get("categories") or []]
                or community.categories,
                "created_at": data.get("created_at") or community.created_at,
                "details_included": True,
                "enriched_by": self.name,
            }
        )
