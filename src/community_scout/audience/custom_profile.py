"""Runtime audience tweaks when the user supplies free-text search terms."""

from __future__ import annotations

import re

from community_scout.audience.profile import AudienceProfile, Niche


def _match_tokens_from_terms(terms: list[str]) -> list[str]:
    tokens: list[str] = []
    for term in terms:
        tokens.append(term.strip())
        for word in re.split(r"\W+", term.lower()):
            if len(word) >= 3:
                tokens.append(word)
    return list(dict.fromkeys(t for t in tokens if t))


def _user_term_keys(terms: list[str]) -> set[str]:
    keys: set[str] = set()
    for term in terms:
        keys.add(term.lower().strip())
        for word in re.split(r"\W+", term.lower()):
            if word:
                keys.add(word)
    return keys


def _drop_conflicting_terms(blocklist: list[str], user_keys: set[str]) -> list[str]:
    kept: list[str] = []
    for item in blocklist:
        low = item.lower()
        if low in user_keys:
            continue
        if any(low in key or key in low for key in user_keys):
            continue
        kept.append(item)
    return kept


def apply_custom_terms_to_profile(
    profile: AudienceProfile,
    extra_terms: list[str],
    *,
    profile_niches_skipped: bool,
) -> AudienceProfile:
    """Score discovered groups against the user's topics, not only the YAML niche list."""
    if not extra_terms:
        return profile
    match_terms = _match_tokens_from_terms(extra_terms)
    custom = Niche(name="custom", weight=1.0, search=list(extra_terms), match=match_terms)
    niches = [custom] if profile_niches_skipped else [*profile.niches, custom]
    user_keys = _user_term_keys(extra_terms)
    signals = profile.audience_signals.model_copy(
        update={
            "negative": _drop_conflicting_terms(profile.audience_signals.negative, user_keys),
        }
    )
    return profile.model_copy(
        update={
            "niches": niches,
            "audience_signals": signals,
            "penalty_terms": _drop_conflicting_terms(profile.penalty_terms, user_keys),
        }
    )
