"""Single entry point used by every interface (CLI, HTTP API, MCP server, Python callers)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from community_scout.audience.profile import AudienceProfile, list_audiences, load_audience
from community_scout.audience.query_builder import build_queries
from community_scout.config import Settings, load_settings
from community_scout.cost import (
    DEFAULT_KEEP_RATIO,
    DailyRunLimitExceededError,
    check_daily_budget,
    project_cost,
)
from community_scout.http import HttpClient
from community_scout.models import CostEstimate, RunReport
from community_scout.pipeline import Pipeline
from community_scout.providers.registry import create_discovery, create_enricher, provider_status
from community_scout.storage.exporters import export_results
from community_scout.storage.safe_exports import resolve_safe_export
from community_scout.storage.sqlite import SqliteStore


class SearchRequest(BaseModel):
    audience: str | None = Field(None, description="Audience profile id; defaults to settings")
    niches: list[str] | None = Field(None, description="Restrict to these niche names")
    locations: list[str] | None = Field(None, description="Override profile locations")
    extra_terms: list[str] | None = Field(None, description="Additional free-text search terms")
    max_queries: int | None = Field(None, ge=1, description="Cap on generated search queries")
    max_items: int | None = Field(None, ge=1, le=10_000, description="Candidate groups to fetch")
    provider: str | None = Field(None, description="Discovery provider override")
    enricher: str | None = Field(None, description="Enricher override ('none' to disable)")
    max_spend_usd: float | None = Field(None, ge=0, description="Budget override for this run")
    dry_run: bool = Field(False, description="Only plan and estimate; no paid calls")
    force: bool = Field(False, description="Run even if the estimate exceeds the budget")
    export_path: str | None = Field(None, description="Write results to .csv/.json/.jsonl")


class ScoutService:
    def __init__(
        self,
        settings: Settings | None = None,
        store: SqliteStore | None = None,
        http: HttpClient | None = None,
    ) -> None:
        self.settings = settings or load_settings()
        self.store = store or SqliteStore(self.settings.app.db_path)
        self.http = http

    def audience(self, audience_id: str | None = None) -> AudienceProfile:
        app = self.settings.app
        return load_audience(audience_id or app.default_audience, app.audiences_dir)

    def audiences(self) -> list[str]:
        return list_audiences(self.settings.app.audiences_dir)

    def providers(self) -> list[dict[str, Any]]:
        return provider_status(self.settings)

    def _pipeline(self, request: SearchRequest) -> tuple[Pipeline, list[Any], int]:
        app = self.settings.app
        profile = self.audience(request.audience)
        queries = build_queries(
            profile,
            niches=request.niches,
            locations=request.locations,
            extra_terms=request.extra_terms,
            limit=request.max_queries,
        )
        discovery = create_discovery(request.provider or app.provider, self.settings, self.http)
        enricher = create_enricher(
            request.enricher if request.enricher is not None else app.enricher,
            self.settings,
            self.http,
        )
        pipeline = Pipeline(profile, discovery, enricher, app.pipeline)
        return pipeline, queries, request.max_items or app.pipeline.max_items

    def estimate(self, request: SearchRequest) -> CostEstimate:
        pipeline, queries, max_items = self._pipeline(request)
        return pipeline.estimate(queries, max_items)

    def search(
        self,
        request: SearchRequest,
        *,
        allow_force: bool = False,
        confine_exports: bool = True,
        enforce_daily_budget: bool = False,
    ) -> RunReport:
        pipeline, queries, max_items = self._pipeline(request)
        configured_cap = self.settings.app.budget.max_spend_usd
        requested = request.max_spend_usd if request.max_spend_usd is not None else configured_cap
        budget = min(requested, configured_cap)
        capped_items = min(max_items, self.settings.app.pipeline.max_items)
        if enforce_daily_budget and not request.dry_run:
            estimate = pipeline.estimate(queries, capped_items)
            since = (datetime.now(UTC) - timedelta(hours=24)).isoformat()
            budget_cfg = self.settings.app.budget
            spent = self.store.sum_usd_since(since, exclude_providers=frozenset({"fake"}))
            check_daily_budget(estimate, spent, budget_cfg.daily_max_spend_usd)
            paid_runs = self.store.count_paid_runs_since(since)
            if paid_runs >= budget_cfg.max_paid_runs_per_day:
                raise DailyRunLimitExceededError(budget_cfg.max_paid_runs_per_day)
        report = pipeline.run(
            queries,
            max_items=capped_items,
            max_spend_usd=budget,
            dry_run=request.dry_run,
            force=request.force if allow_force else False,
        )
        if not report.dry_run:
            self.store.save_run(report)
            if request.export_path:
                export_target = (
                    resolve_safe_export(self.settings.app.exports_dir, request.export_path)
                    if confine_exports
                    else Path(request.export_path)
                )
                export_results(report.results, export_target)
        return report

    def project(
        self,
        communities: int,
        provider: str | None = None,
        enricher: str | None = None,
        keep_ratio: float = DEFAULT_KEEP_RATIO,
    ) -> CostEstimate:
        app = self.settings.app
        return project_cost(
            app,
            communities,
            provider or app.provider,
            enricher if enricher is not None else app.enricher,
            keep_ratio,
        )

    def runs(self, limit: int = 20) -> list[dict[str, Any]]:
        return self.store.list_runs(limit)

    def run(self, run_id: str) -> RunReport | None:
        return self.store.get_run(run_id)

    def top_communities(self, limit: int = 50, min_score: float = 0.0) -> list[dict[str, Any]]:
        return self.store.top_communities(limit, min_score)

    def export_run(self, run_id: str, path: str | Path, *, confine_exports: bool = True) -> Path:
        report = self.run(run_id)
        if report is None:
            raise LookupError(f"Run '{run_id}' not found")
        target = (
            resolve_safe_export(self.settings.app.exports_dir, str(path))
            if confine_exports
            else Path(path)
        )
        return export_results(report.results, target)
