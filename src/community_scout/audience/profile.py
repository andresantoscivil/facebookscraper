from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, Field


class Niche(BaseModel):
    name: str
    weight: float = Field(ge=0, le=1)
    search: list[str]
    match: list[str]


class AudienceSignals(BaseModel):
    positive: list[str] = Field(default_factory=list)
    negative: list[str] = Field(default_factory=list)


class ScoringWeights(BaseModel):
    popularity: float = 0.30
    activity: float = 0.15
    niche_fit: float = 0.25
    us_fit: float = 0.15
    audience_fit: float = 0.10
    openness: float = 0.05

    def normalized(self) -> dict[str, float]:
        raw = self.model_dump()
        total = sum(raw.values()) or 1.0
        return {key: value / total for key, value in raw.items()}


class ScoringConfig(BaseModel):
    weights: ScoringWeights = Field(default_factory=ScoringWeights)
    unknown_activity: float = 0.3
    penalty_per_term: float = 15.0
    penalty_per_negative_signal: float = 10.0


class AudienceTarget(BaseModel):
    country: str | None = None
    gender: str | None = None
    min_age: int | None = None


class AudienceProfile(BaseModel):
    id: str
    name: str
    description: str = ""
    target: AudienceTarget = Field(default_factory=AudienceTarget)
    niches: list[Niche]
    locations: list[str] = Field(default_factory=list)
    audience_signals: AudienceSignals = Field(default_factory=AudienceSignals)
    us_signals: list[str] = Field(default_factory=list)
    foreign_signals: list[str] = Field(default_factory=list)
    penalty_terms: list[str] = Field(default_factory=list)
    scoring: ScoringConfig = Field(default_factory=ScoringConfig)

    def niche(self, name: str) -> Niche | None:
        return next((n for n in self.niches if n.name == name), None)


def _audience_id(raw: str) -> str:
    text = raw.strip()
    if not text or "/" in text or "\\" in text or ".." in text:
        msg = "Audience id must be a simple name such as us_men_35_plus"
        raise ValueError(msg)
    name = Path(text).name
    if name.count(".") > 1:
        msg = "Audience id must be a profile name, not a file path"
        raise ValueError(msg)
    suffix = Path(name).suffix.lower()
    if suffix and suffix not in {".yaml", ".yml"}:
        msg = "Audience id must be a profile name, not a file path"
        raise ValueError(msg)
    return Path(name).stem


def load_audience(audience: str, audiences_dir: Path | str = "config/audiences") -> AudienceProfile:
    """Load an audience profile by id from ``audiences_dir`` (never an arbitrary path)."""
    audience_id = _audience_id(audience)
    base = Path(audiences_dir).resolve()
    path = (base / f"{audience_id}.yaml").resolve()
    if not path.is_relative_to(base):
        msg = "Audience id must stay under the audiences folder"
        raise ValueError(msg)
    if not path.exists():
        available = sorted(p.stem for p in base.glob("*.yaml"))
        raise FileNotFoundError(f"Audience '{audience_id}' not found. Available: {available}")
    with path.open(encoding="utf-8") as fh:
        return AudienceProfile.model_validate(yaml.safe_load(fh))


def list_audiences(audiences_dir: Path | str = "config/audiences") -> list[str]:
    return sorted(p.stem for p in Path(audiences_dir).glob("*.yaml"))
