from __future__ import annotations

from community_scout.audience.custom_profile import apply_custom_terms_to_profile
from community_scout.audience.profile import AudienceProfile
from community_scout.audience.scorer import Scorer
from community_scout.models import Community


def test_custom_terms_score_dating_group(profile: AudienceProfile) -> None:
    tuned = apply_custom_terms_to_profile(
        profile,
        ["singles over 40", "divorced men dating"],
        profile_niches_skipped=True,
    )
    scorer = Scorer(tuned)
    group = Community.model_validate(
        {
            "key": "singles",
            "name": "Singles Over 40 Dating USA",
            "description": "Divorced men meeting new people",
            "url": "https://www.facebook.com/groups/singles/",
            "member_count": 50_000,
            "posts_per_day": 12,
            "source_provider": "test",
        }
    )
    scored = scorer.score(group)
    assert scored.niche_fit > 0.3
    assert "custom" in scored.matched_niches


def test_user_term_not_in_negative_penalty(profile: AudienceProfile) -> None:
    tuned = apply_custom_terms_to_profile(
        profile,
        ["women who hunt"],
        profile_niches_skipped=True,
    )
    assert "women" not in [s.lower() for s in tuned.audience_signals.negative]
    scorer = Scorer(tuned)
    group = Community.model_validate(
        {
            "key": "w",
            "name": "Women who hunt together",
            "description": "Ladies hunting",
            "url": "https://www.facebook.com/groups/w/",
            "member_count": 10_000,
            "source_provider": "test",
        }
    )
    base_neg = "ladies" in profile.audience_signals.negative
    scored = scorer.score(group)
    if base_neg:
        assert scored.total >= 0
