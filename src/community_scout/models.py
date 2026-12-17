from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

Privacy = Literal["public", "private", "unknown"]


def utcnow() -> datetime:
    return datetime.now(UTC)


class SearchQuery(BaseModel):
    term: str
    location: str | None = None
    niche: str | None = None

    @property
    def text(self) -> str:
        return f"{self.term} {self.location}" if self.location else self.term


class Community(BaseModel):
    """A Facebook group normalized from any provider."""

    key: str = Field(description="Stable dedupe key: numeric group id or lowercase vanity name")
    platform: Literal["facebook"] = "facebook"
    name: str
    url: str
    group_id: str | None = None
    description: str | None = None
    member_count: int | None = None
    posts_per_day: float | None = None
    posts_last_month: int | None = None
    privacy: Privacy = "unknown"
    locations: list[str] = Field(default_factory=list)
    categories: list[str] = Field(default_factory=list)
    created_at: str | None = None
    snippet: str | None = None
    source_provider: str
    source_query: str | None = None
    details_included: bool = False
    enriched_by: str | None = None
    fetched_at: datetime = Field(default_factory=utcnow)

    def text_blob(self) -> str:
        parts = [self.name, self.description or "", self.snippet or "", " ".join(self.locations)]
        parts.extend(self.categories)
        return " ".join(parts).lower()


class ScoreBreakdown(BaseModel):
    popularity: float
    activity: float
    niche_fit: float
    us_fit: float
    audience_fit: float
    openness: float
    penalty: float
    total: float
    matched_niches: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class ScoredCommunity(BaseModel):
    community: Community
    score: ScoreBreakdown
    rank: int = 0


class CostLine(BaseModel):
    provider: str
    role: Literal["discovery", "enrichment"]
    requests: int
    billable_units: int
    unit: str
    usd_low: float
    usd_high: float
    free_allowance: str | None = None


class CostEstimate(BaseModel):
    lines: list[CostLine] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)

    @property
    def usd_low(self) -> float:
        return round(sum(line.usd_low for line in self.lines), 4)

    @property
    def usd_high(self) -> float:
        return round(sum(line.usd_high for line in self.lines), 4)

    @property
    def requests(self) -> int:
        return sum(line.requests for line in self.lines)

    def summary(self) -> dict[str, Any]:
        return {
            "usd_low": self.usd_low,
            "usd_high": self.usd_high,
            "requests": self.requests,
            "lines": [line.model_dump() for line in self.lines],
            "notes": self.notes,
        }


class RunReport(BaseModel):
    run_id: str
    audience: str
    provider: str
    enricher: str | None
    queries: list[SearchQuery]
    estimate: CostEstimate
    candidates: int = 0
    enriched: int = 0
    kept: int = 0
    dry_run: bool = False
    started_at: datetime = Field(default_factory=utcnow)
    finished_at: datetime | None = None
    results: list[ScoredCommunity] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    dropped: dict[str, int] = Field(
        default_factory=dict,
        description="Groups removed by min_members, min_score, or foreign filters",
    )
