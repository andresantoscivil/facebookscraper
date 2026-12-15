from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_CONFIG_PATH = Path("config/settings.yaml")


class PriceRange(BaseModel):
    low: float = 0.0
    high: float = 0.0


class BudgetConfig(BaseModel):
    max_spend_usd: float = 5.0
    daily_max_spend_usd: float = 5.0
    max_paid_runs_per_day: int = 10


class PipelineConfig(BaseModel):
    max_items: int = 300
    enrich_top_n: int = 50
    min_members: int = 1000
    min_score: float = 35.0
    drop_foreign: bool = True
    max_results: int = 200


class HttpConfig(BaseModel):
    timeout_seconds: float = 60.0
    max_retries: int = 3


class AppConfig(BaseModel):
    provider: str = "fake"
    enricher: str = "none"
    default_audience: str = "us_men_35_plus"
    audiences_dir: Path = Path("config/audiences")
    db_path: Path = Path("data/scout.db")
    exports_dir: Path = Path("exports")
    budget: BudgetConfig = Field(default_factory=BudgetConfig)
    pipeline: PipelineConfig = Field(default_factory=PipelineConfig)
    providers: dict[str, dict[str, Any]] = Field(default_factory=dict)
    http: HttpConfig = Field(default_factory=HttpConfig)
    pricing: dict[str, dict[str, Any]] = Field(default_factory=dict)

    def provider_options(self, name: str) -> dict[str, Any]:
        return dict(self.providers.get(name, {}))

    def pricing_for(self, name: str) -> dict[str, Any]:
        return dict(self.pricing.get(name, {}))


class Secrets(BaseSettings):
    """API keys, read from the environment or a `.env` file. Never logged or exported."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    apify_token: str | None = None
    serpapi_api_key: str | None = None
    brave_search_api_key: str | None = None
    scrapecreators_api_key: str | None = None

    scout_provider: str | None = None
    scout_enricher: str | None = None
    scout_max_spend_usd: float | None = None
    scout_db_path: str | None = None


class Settings(BaseModel):
    app: AppConfig
    secrets: Secrets

    model_config = {"arbitrary_types_allowed": True}


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a mapping at the top level")
    return data


def project_home() -> Path:
    """Root for relative paths and `.env`: $SCOUT_HOME, else the current directory."""
    return Path(os.environ.get("SCOUT_HOME") or ".").resolve()


def load_settings(
    config_path: Path | str | None = None, secrets: Secrets | None = None
) -> Settings:
    home = project_home()
    path = Path(config_path or os.environ.get("SCOUT_CONFIG") or DEFAULT_CONFIG_PATH)
    if not path.is_absolute():
        path = home / path
    app = AppConfig.model_validate(_read_yaml(path))
    for attr in ("audiences_dir", "db_path", "exports_dir"):
        value: Path = getattr(app, attr)
        if not value.is_absolute():
            setattr(app, attr, home / value)
    env_file = home / ".env"
    if secrets is None:
        secrets = Secrets(_env_file=env_file if env_file.exists() else None)

    if secrets.scout_provider:
        app.provider = secrets.scout_provider
    if secrets.scout_enricher:
        app.enricher = secrets.scout_enricher
    if secrets.scout_max_spend_usd is not None:
        app.budget.max_spend_usd = secrets.scout_max_spend_usd
    if secrets.scout_db_path:
        app.db_path = Path(secrets.scout_db_path)

    return Settings(app=app, secrets=secrets)
