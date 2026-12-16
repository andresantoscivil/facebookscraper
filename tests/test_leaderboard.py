from __future__ import annotations

import pytest

from community_scout.models import (
    Community,
    RunReport,
    ScoreBreakdown,
    ScoredCommunity,
    SearchQuery,
)
from community_scout.service import ScoutService, SearchRequest
from community_scout.storage.sqlite import SqliteStore
from tests.conftest import make_settings


@pytest.fixture
def memory_service() -> ScoutService:
    settings = make_settings()
    store = SqliteStore(":memory:")
    return ScoutService(settings=settings, store=store)


def test_leaderboard_filters_by_niche(memory_service: ScoutService) -> None:
    fishing = ScoredCommunity(
        community=Community(
            key="a",
            name="A",
            url="https://www.facebook.com/groups/a/",
            source_provider="fake",
        ),
        score=ScoreBreakdown(
            popularity=50,
            activity=50,
            niche_fit=80,
            us_fit=50,
            audience_fit=50,
            openness=50,
            penalty=0,
            total=70,
            matched_niches=["fishing"],
        ),
        rank=1,
    )
    hunting = ScoredCommunity(
        community=Community(
            key="b",
            name="B",
            url="https://www.facebook.com/groups/b/",
            source_provider="fake",
        ),
        score=ScoreBreakdown(
            popularity=50,
            activity=50,
            niche_fit=80,
            us_fit=50,
            audience_fit=50,
            openness=50,
            penalty=0,
            total=65,
            matched_niches=["hunting"],
        ),
        rank=1,
    )
    report = RunReport(
        run_id="abc123def456",
        audience="us_men_35_plus",
        provider="fake",
        enricher=None,
        queries=[SearchQuery(term="x")],
        estimate=memory_service.estimate(SearchRequest(provider="fake", dry_run=True)),
        candidates=2,
        kept=2,
        results=[fishing, hunting],
    )
    memory_service.store.save_run(report)
    assert len(memory_service.leaderboard(min_score=0, limit=10)) == 2
    fish_only = memory_service.leaderboard(niche="fishing", min_score=0, limit=10)
    assert len(fish_only) == 1
    assert fish_only[0]["community"]["key"] == "a"
