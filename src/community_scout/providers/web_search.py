"""Shared logic for providers that discover groups through a web search API.

They search `site:facebook.com/groups <term> <location>` and read the group name, link and,
when the result snippet shows them, the member count, activity and privacy.
"""

from __future__ import annotations

import html
import re

from community_scout.models import Community, CostLine, SearchQuery
from community_scout.parsing import (
    clean_title,
    parse_group_url,
    parse_member_count,
    parse_posts_per_day,
    parse_privacy,
)
from community_scout.providers.base import ProviderContext

_TAGS = re.compile(r"<[^>]+>")


def search_text(query: SearchQuery) -> str:
    return f"site:facebook.com/groups {query.text}"


def strip_html(text: str | None) -> str:
    return html.unescape(_TAGS.sub("", text or "")).strip()


def result_to_community(
    *,
    title: str,
    url: str,
    snippet: str,
    provider: str,
    query: SearchQuery,
) -> Community | None:
    parsed = parse_group_url(url)
    if not parsed:
        return None
    key, canonical = parsed
    text = f"{title} {snippet}"
    privacy_hint = re.search(r"\b(public|private)\s+group\b", text, re.IGNORECASE)
    return Community(
        key=key,
        name=clean_title(strip_html(title)) or key,
        url=canonical,
        group_id=key if key.isdigit() else None,
        member_count=parse_member_count(text),
        posts_per_day=parse_posts_per_day(text),
        privacy=parse_privacy(privacy_hint.group(0) if privacy_hint else None),
        snippet=strip_html(snippet) or None,
        source_provider=provider,
        source_query=query.text,
    )


def estimate_search_cost(
    ctx: ProviderContext,
    queries: list[SearchQuery],
    pages_per_query: int,
    free_allowance: str,
) -> CostLine:
    # Worst case: every query and page is fetched. Searching stops early at `max_items`.
    requests = len(queries) * pages_per_query
    low, high = ctx.price("per_request")
    return CostLine(
        provider=ctx.name,
        role="discovery",
        requests=requests,
        billable_units=requests,
        unit="search",
        usd_low=round(requests * low, 4),
        usd_high=round(requests * high, 4),
        free_allowance=free_allowance,
    )
