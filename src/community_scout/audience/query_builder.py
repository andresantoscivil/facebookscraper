from __future__ import annotations

from collections.abc import Iterable

from community_scout.audience.profile import AudienceProfile
from community_scout.models import SearchQuery


def build_queries(
    profile: AudienceProfile,
    niches: Iterable[str] | None = None,
    locations: Iterable[str] | None = None,
    extra_terms: Iterable[str] | None = None,
    limit: int | None = None,
) -> list[SearchQuery]:
    """Expand niche search terms x locations into unique search queries.

    Terms are interleaved across niches so that a `limit` keeps a spread of topics instead of
    exhausting the first niche.
    """
    if niches is not None:
        wanted = set(niches)
        selected = [n for n in profile.niches if n.name in wanted]
        if wanted and not selected:
            known = [n.name for n in profile.niches]
            raise ValueError(f"No niche matches {sorted(wanted)}. Known niches: {known}")
    else:
        selected = list(profile.niches)

    place_list: list[str | None] = (
        list(locations) if locations is not None else list(profile.locations)
    )
    if not place_list:
        place_list = [None]

    columns = [[(term, niche.name) for term in niche.search] for niche in selected]
    interleaved: list[tuple[str, str | None]] = []
    interleaved.extend((term, "custom") for term in (extra_terms or []))
    for row in range(max((len(c) for c in columns), default=0)):
        interleaved.extend(column[row] for column in columns if row < len(column))

    queries: list[SearchQuery] = []
    seen: set[tuple[str, str | None]] = set()
    for term, niche_name in interleaved:
        for place in place_list:
            key = (term.lower().strip(), place.lower().strip() if place else None)
            if key in seen:
                continue
            seen.add(key)
            queries.append(SearchQuery(term=term.strip(), location=place, niche=niche_name))
            if limit is not None and len(queries) >= limit:
                return queries
    return queries
