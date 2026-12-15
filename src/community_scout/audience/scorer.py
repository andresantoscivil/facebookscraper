from __future__ import annotations

import math

from community_scout.audience.geo import contains_term, us_state_mentions
from community_scout.audience.profile import AudienceProfile
from community_scout.models import Community, ScoreBreakdown, ScoredCommunity


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


class Scorer:
    """Explainable 0-100 score of how popular a group is and how well it fits the audience.

    Every component is in [0, 1]; the total is their weighted sum times 100, minus penalties.
    """

    def __init__(self, profile: AudienceProfile) -> None:
        self.profile = profile
        self.weights = profile.scoring.weights.normalized()

    def popularity(self, community: Community) -> float:
        if not community.member_count:
            return 0.0
        # 100 members -> 0, 1,000,000 members -> 1
        return _clamp((math.log10(community.member_count) - 2) / 4)

    def activity(self, community: Community) -> float:
        if community.posts_per_day is None:
            return self.profile.scoring.unknown_activity
        # 0 posts/day -> 0, 100+ posts/day -> 1
        return _clamp(math.log10(1 + community.posts_per_day) / math.log10(101))

    def niche_fit(self, text: str) -> tuple[float, list[str]]:
        matched: list[tuple[str, float]] = []
        for niche in self.profile.niches:
            hits = sum(1 for term in niche.match if contains_term(text, term))
            if hits:
                matched.append((niche.name, niche.weight * min(1.0, 0.6 + 0.2 * (hits - 1))))
        if not matched:
            return 0.0, []
        best = max(score for _, score in matched)
        return _clamp(best + 0.1 * (len(matched) - 1)), [name for name, _ in matched]

    def us_fit(self, community: Community, text: str) -> tuple[float, list[str]]:
        raw = " ".join([community.name, community.description or "", *community.locations])
        us_hits = [s for s in self.profile.us_signals if contains_term(text, s)]
        us_hits += us_state_mentions(text, raw)
        foreign_hits = [s for s in self.profile.foreign_signals if contains_term(text, s)]
        notes: list[str] = []
        if us_hits:
            notes.append(f"us signals: {', '.join(sorted(set(us_hits))[:5])}")
        if foreign_hits:
            notes.append(f"foreign signals: {', '.join(sorted(set(foreign_hits))[:5])}")
        if us_hits and foreign_hits:
            return 0.6, notes
        if us_hits:
            return 1.0, notes
        if foreign_hits:
            return 0.0, notes
        return 0.5, notes

    def audience_fit(self, text: str) -> float:
        signals = self.profile.audience_signals
        positive = sum(1 for s in signals.positive if contains_term(text, s))
        negative = sum(1 for s in signals.negative if contains_term(text, s))
        return _clamp(0.5 + 0.15 * positive - 0.25 * negative)

    @staticmethod
    def openness(community: Community) -> float:
        return {"public": 1.0, "unknown": 0.7, "private": 0.5}[community.privacy]

    def score(self, community: Community) -> ScoreBreakdown:
        text = community.text_blob()
        niche_fit, niches = self.niche_fit(text)
        us_fit, notes = self.us_fit(community, text)
        components = {
            "popularity": self.popularity(community),
            "activity": self.activity(community),
            "niche_fit": niche_fit,
            "us_fit": us_fit,
            "audience_fit": self.audience_fit(text),
            "openness": self.openness(community),
        }
        scoring = self.profile.scoring
        penalty_terms = [t for t in self.profile.penalty_terms if contains_term(text, t)]
        negative = [s for s in self.profile.audience_signals.negative if contains_term(text, s)]
        penalty = (
            scoring.penalty_per_term * len(penalty_terms)
            + scoring.penalty_per_negative_signal * len(negative)
        )
        if penalty_terms:
            notes.append(f"penalized for: {', '.join(penalty_terms)}")
        if negative:
            notes.append(f"off-audience signals: {', '.join(negative)}")
        if community.member_count is None:
            notes.append("member count unknown")

        weighted = sum(self.weights[name] * value for name, value in components.items())
        total = _clamp(weighted * 100 - penalty, 0, 100)
        return ScoreBreakdown(
            **{k: round(v, 3) for k, v in components.items()},
            penalty=round(penalty, 1),
            total=round(total, 1),
            matched_niches=niches,
            notes=notes,
        )

    def rank(self, communities: list[Community]) -> list[ScoredCommunity]:
        scored = [ScoredCommunity(community=c, score=self.score(c)) for c in communities]
        scored.sort(
            key=lambda s: (s.score.total, s.community.member_count or 0),
            reverse=True,
        )
        for index, item in enumerate(scored, start=1):
            item.rank = index
        return scored
