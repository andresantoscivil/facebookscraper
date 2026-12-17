"""Apify Actor provider (default actor: topapi~facebook-groups-search-scraper).

The actor finds groups through a web index and reads each group's public About data, so a
single run returns exact member counts and activity. Billing is per delivered group.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import quote

from community_scout.http import HttpError
from community_scout.models import Community, CostLine, SearchQuery
from community_scout.parsing import (
    parse_group_url,
    parse_member_count,
    parse_posts_per_day,
    parse_privacy,
    to_float,
    to_int,
)
from community_scout.providers.base import ProviderContext, ProviderError, SearchResult

API_BASE = "https://api.apify.com/v2"
TERMINAL = frozenset({"SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"})
APIFY_BILLING_MSG = (
    "Saldo do Apify esgotado. Recarregue em https://console.apify.com/billing e rode de novo."
)
_RUN_ID = re.compile(r"^[A-Za-z0-9]{8,32}$")


def _apify_http_error(exc: HttpError) -> ProviderError:
    blob = f"{exc} {exc.body or ''}".lower()
    if exc.status_code in (402, 403) or any(
        key in blob for key in ("usage", "credit", "billing", "limit", "exceeded")
    ):
        return ProviderError(APIFY_BILLING_MSG)
    return ProviderError(f"Apify request failed: {exc}")


def _billing_message_from_run(run: dict[str, Any]) -> str | None:
    status = str(run.get("status") or "").upper()
    if status != "FAILED":
        return None
    blob = str(run.get("statusMessage") or run.get("errorMessage") or "").lower()
    if any(key in blob for key in ("usage", "credit", "billing", "limit", "payment")):
        return APIFY_BILLING_MSG
    return None


class ApifyProvider:
    name = "apify"
    env_var = "APIFY_TOKEN"

    def __init__(self, ctx: ProviderContext, sleep: Callable[[float], None] = time.sleep) -> None:
        self.ctx = ctx
        self._sleep = sleep
        opts = ctx.options
        self.actor_id: str = str(opts.get("actor_id", "topapi~facebook-groups-search-scraper"))
        self.include_details: bool = bool(opts.get("include_details", True))
        self.privacy: str = str(opts.get("privacy", "any"))
        self.max_groups_per_query: int | None = to_int(opts.get("max_groups_per_query"))
        self.poll_interval = float(opts.get("poll_interval_seconds", 10))
        self.run_timeout = float(opts.get("run_timeout_seconds", 1800))
        self.extra_input: dict[str, Any] = dict(opts.get("extra_input") or {})

    def is_configured(self) -> bool:
        return bool(self.ctx.api_key)

    def unit_price(self) -> tuple[float, float]:
        return self.ctx.price("details_row" if self.include_details else "search_row")

    def estimate_cost(self, queries: list[SearchQuery], max_items: int) -> CostLine:
        low, high = self.unit_price()
        return CostLine(
            provider=self.name,
            role="discovery",
            requests=1,
            billable_units=max_items,
            unit="group",
            usd_low=round(max_items * low, 4),
            usd_high=round(max_items * high, 4),
            free_allowance="$5 of Apify usage free every month",
        )

    def build_input(
        self, queries: list[SearchQuery], max_items: int, min_members: int | None
    ) -> dict[str, Any]:
        terms = list(dict.fromkeys(q.term for q in queries))
        locations = list(dict.fromkeys(q.location for q in queries if q.location))
        payload: dict[str, Any] = {
            "searchQueries": terms,
            "maxItems": max_items,
            "includeDetails": self.include_details,
            "privacy": self.privacy,
            "requireKeywordMatch": True,
        }
        if locations:
            payload["locations"] = locations
        if self.max_groups_per_query:
            payload["maxGroupsPerQuery"] = self.max_groups_per_query
        if min_members:
            payload["minMembers"] = min_members
        payload.update(self.extra_input)
        return payload

    def _auth_headers(self) -> dict[str, str]:
        token = self.ctx.require_key(self.env_var)
        return {"Authorization": f"Bearer {token}"}

    def account_usage(self) -> dict[str, float]:
        """Monthly Apify spend vs limit (USD), when the token is valid."""
        headers = self._auth_headers()
        try:
            payload = self.ctx.http.get_json(f"{API_BASE}/users/me/limits", headers=headers)
        except HttpError as exc:
            raise _apify_http_error(exc) from exc
        data = payload.get("data") if isinstance(payload, dict) else payload
        if not isinstance(data, dict):
            data = payload if isinstance(payload, dict) else {}
        used = (
            data.get("currentUsageUsd")
            or data.get("monthlyUsageUsd")
            or data.get("usageUsd")
            or 0.0
        )
        limit = (
            data.get("maxMonthlyUsageUsd")
            or data.get("monthlyUsageLimitUsd")
            or data.get("limitUsd")
            or 0.0
        )
        return {"used_usd": float(used), "limit_usd": float(limit)}

    def _run_charge_params(self, max_items: int) -> dict[str, Any]:
        _, high = self.unit_price()
        if not high:
            return {}
        return {"maxTotalChargeUsd": round(max_items * high, 2) or 0.01}

    def start_run(
        self,
        queries: list[SearchQuery],
        *,
        max_items: int,
        min_members: int | None = None,
    ) -> dict[str, Any]:
        """Start an Actor run and return immediately (no long HTTP poll)."""
        headers = self._auth_headers()
        params: dict[str, Any] = {"waitForFinish": 0, **self._run_charge_params(max_items)}
        try:
            payload = self.ctx.http.post_json(
                f"{API_BASE}/acts/{self.actor_id}/runs",
                headers=headers,
                params=params,
                json=self.build_input(queries, max_items, min_members),
            )["data"]
            return dict(payload)
        except HttpError as exc:
            raise _apify_http_error(exc) from exc

    def get_run(self, run_id: str, *, wait_for_finish: int = 0) -> dict[str, Any]:
        if not _RUN_ID.match(run_id):
            raise ProviderError("Invalid Apify run id")
        headers = self._auth_headers()
        try:
            payload = self.ctx.http.get_json(
                f"{API_BASE}/actor-runs/{quote(run_id, safe='')}",
                headers=headers,
                params={"waitForFinish": wait_for_finish},
            )["data"]
            return dict(payload)
        except HttpError as exc:
            raise _apify_http_error(exc) from exc

    def result_from_run(self, run: dict[str, Any], *, max_items: int) -> SearchResult:
        result = SearchResult(requests_made=1)
        billing = _billing_message_from_run(run)
        if billing:
            raise ProviderError(billing)
        status = run.get("status")
        if status not in (None, "SUCCEEDED"):
            result.warnings.append(f"Apify run ended with status {status}")
        dataset_id = run.get("defaultDatasetId")
        if not dataset_id:
            result.warnings.append("Apify run has no dataset yet")
            return result
        headers = self._auth_headers()
        try:
            items = self.ctx.http.get_json(
                f"{API_BASE}/datasets/{dataset_id}/items",
                headers=headers,
                params={"clean": "true", "format": "json", "limit": max_items},
            )
            result.requests_made += 1
        except HttpError as exc:
            raise _apify_http_error(exc) from exc
        for item in items if isinstance(items, list) else []:
            community = self.to_community(item)
            if community:
                result.communities.append(community)
        return result

    def search(
        self,
        queries: list[SearchQuery],
        *,
        max_items: int,
        min_members: int | None = None,
    ) -> SearchResult:
        run = self.start_run(queries, max_items=max_items, min_members=min_members)
        result = SearchResult(requests_made=1)
        headers = self._auth_headers()
        deadline = time.monotonic() + self.run_timeout
        while run.get("status") not in TERMINAL:
            if time.monotonic() > deadline:
                result.warnings.append("Apify run did not finish in time; partial results")
                break
            self._sleep(self.poll_interval)
            try:
                run = self.ctx.http.get_json(
                    f"{API_BASE}/actor-runs/{run['id']}",
                    headers=headers,
                    params={"waitForFinish": 60},
                )["data"]
                result.requests_made += 1
            except HttpError as exc:
                raise _apify_http_error(exc) from exc

        collected = self.result_from_run(run, max_items=max_items)
        result.communities = collected.communities
        result.warnings.extend(collected.warnings)
        result.requests_made += collected.requests_made
        return result

    def to_community(self, item: dict[str, Any]) -> Community | None:
        vanity = str(item.get("vanity") or "").strip()
        group_id = str(item.get("groupId") or item.get("id") or "").strip() or None
        url = str(item.get("groupUrl") or item.get("url") or item.get("link") or "").strip()
        if not url and vanity:
            url = f"https://www.facebook.com/groups/{vanity}/"
        if not url and group_id:
            url = f"https://www.facebook.com/groups/{group_id}/"
        parsed = parse_group_url(url) if url else None
        if not parsed and not group_id and not vanity:
            return None
        key = (parsed[0] if parsed else (vanity or group_id or "")).lower()
        canonical = (
            parsed[1] if parsed else f"https://www.facebook.com/groups/{vanity or group_id}/"
        )

        members = to_int(item.get("memberCount") or item.get("membersCount"))
        if members is None:
            members = parse_member_count(
                str(item.get("membersText") or item.get("memberInfo") or "")
            )
        posts_per_day = to_float(item.get("postsPerDay"))
        if posts_per_day is None:
            posts_per_day = parse_posts_per_day(
                str(item.get("postFrequencyText") or item.get("postFrequency") or "")
            )

        locations = [
            str(loc.get("name")) for loc in item.get("groupLocations") or [] if loc.get("name")
        ]
        if not locations and item.get("location"):
            locations = [str(item["location"])]
        tags = item.get("tags") or []
        categories = [str(t.get("name") if isinstance(t, dict) else t) for t in tags]
        query = " ".join(str(x) for x in (item.get("query"), item.get("searchLocation")) if x)

        return Community(
            key=key,
            name=str(item.get("groupName") or item.get("name") or item.get("title") or key),
            url=canonical,
            group_id=group_id if group_id and group_id.isdigit() else None,
            description=item.get("description"),
            member_count=members,
            posts_per_day=posts_per_day,
            posts_last_month=to_int(item.get("postsLastMonth")),
            privacy=parse_privacy(
                str(item.get("privacy") or item.get("privacyLabel") or item.get("visibility") or "")
            ),
            locations=locations,
            categories=categories,
            created_at=item.get("createdAt") or item.get("creationDate"),
            snippet=item.get("sourceSnippet") or item.get("snippet"),
            source_provider=self.name,
            source_query=query or None,
            details_included=bool(item.get("detailsIncluded", members is not None)),
        )
