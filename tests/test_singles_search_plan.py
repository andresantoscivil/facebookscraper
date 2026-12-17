from __future__ import annotations

from community_scout.service import ScoutService, SearchRequest


def test_dating_terms_only_build_custom_queries(service: ScoutService) -> None:
    req = SearchRequest(
        audience="us_singles_35_plus",
        provider="fake",
        niches=[],
        extra_terms=["singles over 40", "divorced men", "speed dating"],
        dry_run=True,
        min_score=20,
        min_members=200,
    )
    queries, _est = service.search_plan(req)
    terms = {q.term for q in queries}
    assert "singles over 40" in terms
    assert not any(q.niche == "fishing" for q in queries if q.niche)