"""Cost estimates and the budget guard."""

from __future__ import annotations

import math

from community_scout.config import AppConfig
from community_scout.models import CostEstimate, CostLine

# Fraction of discovered candidates that survive dedupe, filters and min score. Used to
# project how many candidates are needed for a target number of ranked communities.
DEFAULT_KEEP_RATIO = 0.33
# Distinct new groups per web search request, as a fraction of results returned.
WEB_SEARCH_YIELD = 0.5


class DailyRunLimitExceededError(RuntimeError):
    def __init__(self, limit: int) -> None:
        super().__init__(
            f"Paid search limit of {limit} runs in the last 24 hours is reached. Try again later."
        )
        self.limit = limit


class BudgetExceededError(RuntimeError):
    def __init__(
        self,
        estimate: CostEstimate,
        limit: float,
        *,
        message: str | None = None,
    ) -> None:
        super().__init__(
            message
            or (
                f"Estimated cost up to ${estimate.usd_high:.2f} exceeds the "
                f"budget of ${limit:.2f}. Lower max_items/queries, raise "
                "SCOUT_MAX_SPEND_USD, or force the run."
            )
        )
        self.estimate = estimate
        self.limit = limit


def check_budget(estimate: CostEstimate, limit: float) -> None:
    if estimate.usd_high > limit:
        raise BudgetExceededError(estimate, limit)


def check_daily_budget(estimate: CostEstimate, spent_usd: float, daily_limit: float) -> None:
    projected = spent_usd + estimate.usd_high
    if projected > daily_limit:
        raise BudgetExceededError(
            estimate,
            daily_limit,
            message=(
                f"Estimated cost up to ${estimate.usd_high:.2f} would bring the last 24 hours "
                f"to ${projected:.2f}, above the daily cap of ${daily_limit:.2f}. "
                "Try again later or lower max_items/queries."
            ),
        )


def _price(app: AppConfig, provider: str, key: str) -> tuple[float, float]:
    entry = app.pricing_for(provider).get(key) or {}
    return float(entry.get("low", 0.0)), float(entry.get("high", 0.0))


def project_cost(
    app: AppConfig,
    communities: int,
    provider: str,
    enricher: str | None = None,
    keep_ratio: float = DEFAULT_KEEP_RATIO,
) -> CostEstimate:
    """Approximate cost of ending up with `communities` ranked groups."""
    candidates = math.ceil(communities / keep_ratio)
    estimate = CostEstimate(
        notes=[
            f"Assumes ~{candidates} candidates for {communities} kept groups "
            f"(keep ratio {keep_ratio:.0%}).",
        ]
    )

    if provider == "apify":
        include_details = bool(app.provider_options("apify").get("include_details", True))
        low, high = _price(app, "apify", "details_row" if include_details else "search_row")
        estimate.lines.append(
            CostLine(
                provider="apify",
                role="discovery",
                requests=max(1, math.ceil(candidates / 1000)),
                billable_units=candidates,
                unit="group",
                usd_low=round(candidates * low, 4),
                usd_high=round(candidates * high, 4),
                free_allowance="$5 of Apify usage free every month",
            )
        )
    elif provider in ("serpapi", "brave"):
        per_request = int(app.pricing_for(provider).get("results_per_request", 10)) or 10
        searches = math.ceil(candidates / max(1.0, per_request * WEB_SEARCH_YIELD))
        low, high = _price(app, provider, "per_request")
        free = (
            "250 searches free every month"
            if provider == "serpapi"
            else "$5 free every month (~1,000 searches)"
        )
        estimate.lines.append(
            CostLine(
                provider=provider,
                role="discovery",
                requests=searches,
                billable_units=searches,
                unit="search",
                usd_low=round(searches * low, 4),
                usd_high=round(searches * high, 4),
                free_allowance=free,
            )
        )
        if not enricher or enricher == "none":
            estimate.notes.append(
                "Web search snippets only sometimes show member counts and never exact "
                "activity; add an enricher for accurate ranking."
            )
    else:
        estimate.lines.append(
            CostLine(
                provider=provider,
                role="discovery",
                requests=0,
                billable_units=candidates,
                unit="group",
                usd_low=0.0,
                usd_high=0.0,
            )
        )

    if enricher and enricher != "none":
        low, high = _price(app, enricher, "per_request")
        free_once = app.pricing_for(enricher).get("free_one_time_requests")
        estimate.lines.append(
            CostLine(
                provider=enricher,
                role="enrichment",
                requests=candidates,
                billable_units=candidates,
                unit="group",
                usd_low=round(candidates * low, 4),
                usd_high=round(candidates * high, 4),
                free_allowance=f"{free_once} free credits once" if free_once else None,
            )
        )
    return estimate
