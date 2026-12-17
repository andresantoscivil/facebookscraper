import pytest

from community_scout.audience.profile import AudienceProfile
from community_scout.audience.query_builder import build_queries
from community_scout.audience.scorer import Scorer
from community_scout.models import Community


def make(**kwargs: object) -> Community:
    defaults: dict[str, object] = {
        "key": "g",
        "name": "Group",
        "url": "https://www.facebook.com/groups/g/",
        "source_provider": "test",
    }
    defaults.update(kwargs)
    return Community.model_validate(defaults)


def test_queries_interleave_niches(profile: AudienceProfile) -> None:
    queries = build_queries(profile, limit=3)
    assert [q.niche for q in queries] == ["fishing", "hunting", "bbq_grilling"]


def test_queries_cross_locations_and_dedupe(profile: AudienceProfile) -> None:
    queries = build_queries(
        profile, niches=["golf"], locations=["Texas", "Ohio"], extra_terms=["golfers"]
    )
    texts = [q.text for q in queries]
    assert "golf swing tips Texas" in texts
    assert "golf swing tips Ohio" in texts
    assert texts.count("golfers Texas") == 1
    assert len(texts) == len(set(texts))


def test_extra_terms_only_with_empty_niches(profile: AudienceProfile) -> None:
    queries = build_queries(profile, niches=[], extra_terms=["singles over 40", "divorced men"])
    assert all(q.niche in {"custom", None} for q in queries)
    terms = {q.term for q in queries}
    assert "singles over 40" in terms
    assert "divorced men" in terms
    assert not any(q.niche == "fishing" for q in queries)


def test_extra_terms_respected_before_limit(profile: AudienceProfile) -> None:
    queries = build_queries(
        profile,
        niches=["fishing"],
        extra_terms=["custom term"],
        limit=2,
    )
    assert queries[0].term == "custom term"
    assert len(queries) == 2


def test_unknown_niche_raises(profile: AudienceProfile) -> None:
    with pytest.raises(ValueError, match="No niche matches"):
        build_queries(profile, niches=["knitting"])


def test_scorer_prefers_large_active_us_niche_groups(profile: AudienceProfile) -> None:
    scorer = Scorer(profile)
    strong = make(
        name="Texas Deer Hunters",
        description="Whitetail deer hunting",
        member_count=200_000,
        posts_per_day=50,
        privacy="public",
        locations=["Texas"],
    )
    weak = make(name="Recipes", description="Cooking", member_count=500, posts_per_day=0.1)
    s_strong, s_weak = scorer.score(strong), scorer.score(weak)
    assert s_strong.total > 75
    assert s_weak.total < 35
    assert s_strong.matched_niches == ["hunting"]
    assert s_strong.us_fit == 1.0


def test_scorer_penalizes_foreign_off_audience_and_marketplaces(profile: AudienceProfile) -> None:
    scorer = Scorer(profile)
    base = {"member_count": 100_000, "posts_per_day": 20}
    foreign = scorer.score(make(name="UK Carp Fishing", locations=["United Kingdom"], **base))
    women = scorer.score(make(name="Hunting Moms", description="Ladies who hunt", **base))
    market = scorer.score(make(name="Truck parts buy sell", description="for sale", **base))
    neutral = scorer.score(make(name="Truck owners", **base))
    assert foreign.us_fit == 0.0
    assert women.total < neutral.total - 15
    assert market.penalty >= 30
    assert any("penalized" in n for n in market.notes)


def test_ambiguous_state_names_are_not_us_signals(profile: AudienceProfile) -> None:
    scorer = Scorer(profile)
    georgia = scorer.score(make(name="Georgia fishing club"))
    tbilisi = scorer.score(make(name="Fishing club", locations=["Atlanta, GA"]))
    assert georgia.us_fit == 0.5
    assert tbilisi.us_fit == 1.0


def test_rank_orders_and_numbers(profile: AudienceProfile) -> None:
    scorer = Scorer(profile)
    ranked = scorer.rank(
        [
            make(key="a", name="Cooking", member_count=1_000),
            make(key="b", name="Bass fishing USA", member_count=300_000, posts_per_day=40),
        ]
    )
    assert [r.community.key for r in ranked] == ["b", "a"]
    assert [r.rank for r in ranked] == [1, 2]
