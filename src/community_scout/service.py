"""Single entry point used by every interface (CLI, HTTP API, MCP server, Python callers)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from community_scout.audience.custom_profile import apply_custom_terms_to_profile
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
from community_scout.providers.apify import TERMINAL as APIFY_TERMINAL
from community_scout.providers.apify import ApifyProvider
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
    min_score: float | None = Field(None, ge=0, le=100, description="Minimum kept score (0-100)")
    min_members: int | None = Field(None, ge=0, description="Minimum member count when known")
    drop_foreign: bool | None = Field(None, description="Drop groups with clear non-US signals")
    dry_run: bool = Field(False, description="Only plan and estimate; no paid calls")
    force: bool = Field(False, description="Run even if the estimate exceeds the budget")


class ApifyHostedStart(BaseModel):
    apify_run_id: str
    scout_run_id: str
    apify_status: str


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
        profile_niches_skipped = request.niches is not None and len(request.niches) == 0
        if request.extra_terms:
            profile = apply_custom_terms_to_profile(
                profile,
                request.extra_terms,
                profile_niches_skipped=profile_niches_skipped,
            )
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
        pipeline = Pipeline(
            profile,
            discovery,
            enricher,
            app.pipeline,
            filter_overrides={
                "min_score": request.min_score,
                "min_members": request.min_members,
                "drop_foreign": request.drop_foreign,
            },
        )
        return pipeline, queries, request.max_items or app.pipeline.max_items

    def estimate(self, request: SearchRequest) -> CostEstimate:
        pipeline, queries, max_items = self._pipeline(request)
        return pipeline.estimate(queries, max_items)

    def search_plan(self, request: SearchRequest) -> tuple[list[Any], CostEstimate]:
        pipeline, queries, max_items = self._pipeline(request)
        return queries, pipeline.estimate(queries, max_items)

    def _capped_items(self, request: SearchRequest, max_items: int) -> int:
        return min(max_items, self.settings.app.pipeline.max_items)

    def _enforce_daily_budget(
        self,
        pipeline: Pipeline,
        queries: list[Any],
        capped_items: int,
    ) -> None:
        estimate = pipeline.estimate(queries, capped_items)
        since = (datetime.now(UTC) - timedelta(hours=24)).isoformat()
        budget_cfg = self.settings.app.budget
        spent = self.store.sum_usd_since(since, exclude_providers=frozenset({"fake"}))
        check_daily_budget(estimate, spent, budget_cfg.daily_max_spend_usd)
        paid_runs = self.store.count_paid_runs_since(since)
        if paid_runs >= budget_cfg.max_paid_runs_per_day:
            raise DailyRunLimitExceededError(budget_cfg.max_paid_runs_per_day)

    def _run_budget(self, request: SearchRequest) -> float:
        configured_cap = self.settings.app.budget.max_spend_usd
        requested = request.max_spend_usd if request.max_spend_usd is not None else configured_cap
        return min(requested, configured_cap)

    def search(
        self,
        request: SearchRequest,
        *,
        allow_force: bool = False,
        enforce_daily_budget: bool = False,
    ) -> RunReport:
        pipeline, queries, max_items = self._pipeline(request)
        budget = self._run_budget(request)
        capped_items = self._capped_items(request, max_items)
        if enforce_daily_budget and not request.dry_run:
            self._enforce_daily_budget(pipeline, queries, capped_items)
        report = pipeline.run(
            queries,
            max_items=capped_items,
            max_spend_usd=budget,
            dry_run=request.dry_run,
            force=request.force if allow_force else False,
        )
        if not report.dry_run:
            self.store.save_run(report)
        return report

    def start_apify_hosted_search(
        self,
        request: SearchRequest,
        *,
        enforce_daily_budget: bool = False,
    ) -> ApifyHostedStart:
        import uuid

        from community_scout.providers.base import ProviderError

        pipeline, queries, max_items = self._pipeline(request)
        capped_items = self._capped_items(request, max_items)
        if enforce_daily_budget:
            self._enforce_daily_budget(pipeline, queries, capped_items)
        discovery = pipeline.discovery
        if not isinstance(discovery, ApifyProvider):
            raise ProviderError("Hosted Apify flow requires the apify discovery provider")
        from community_scout.cost import check_budget

        check_budget(pipeline.estimate(queries, capped_items), self._run_budget(request))
        run = discovery.start_run(
            queries,
            max_items=capped_items,
            min_members=pipeline.config.min_members or None,
        )
        return ApifyHostedStart(
            apify_run_id=str(run["id"]),
            scout_run_id=uuid.uuid4().hex[:12],
            apify_status=str(run.get("status", "RUNNING")),
        )

    def poll_apify_hosted_search(
        self,
        apify_run_id: str,
        request: SearchRequest,
        *,
        scout_run_id: str,
        wait_seconds: int = 0,
    ) -> tuple[str, RunReport | None]:
        pipeline, queries, max_items = self._pipeline(request)
        capped_items = self._capped_items(request, max_items)
        discovery = pipeline.discovery
        if not isinstance(discovery, ApifyProvider):
            from community_scout.providers.base import ProviderError

            raise ProviderError("Hosted Apify flow requires the apify discovery provider")
        run = discovery.get_run(apify_run_id, wait_for_finish=wait_seconds)
        status = str(run.get("status", "UNKNOWN"))
        if status not in APIFY_TERMINAL:
            return status, None
        found = discovery.result_from_run(run, max_items=capped_items)
        report = RunReport(
            run_id=scout_run_id,
            audience=pipeline.profile.id,
            provider=discovery.name,
            enricher=pipeline.enricher.name if pipeline.enricher else None,
            queries=queries,
            estimate=pipeline.estimate(queries, capped_items),
            dry_run=False,
        )
        report = pipeline.finish_with_discovery(report, found)
        self.store.save_run(report)
        return status, report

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

    def saved_community_count(self, min_score: float = 0.0) -> int:
        return self.store.count_communities(min_score)

    def leaderboard(
        self,
        *,
        niche: str | None = None,
        min_score: float = 0.0,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        cap = min(max(limit, 1), 200)
        fetch = min(cap * 8, 500) if niche else cap
        rows = self.store.top_communities(fetch, min_score)
        if niche:
            want = niche.lower().strip()
            rows = [
                row
                for row in rows
                if any(
                    n.lower() == want for n in (row.get("score") or {}).get("matched_niches", [])
                )
            ]
        return rows[:cap]

    def export_run(self, run_id: str, filename: str) -> Path:
        """Write a previous run under ``exports_dir`` using a safe file name only."""
        report = self.run(run_id)
        if report is None:
            raise LookupError(f"Run '{run_id}' not found")
        target = resolve_safe_export(self.settings.app.exports_dir, filename)
        return export_results(report.results, target, under=self.settings.app.exports_dir)
