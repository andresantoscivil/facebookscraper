"""discover -> dedupe -> pre-rank -> enrich top N -> filter -> score -> rank."""

from __future__ import annotations

import logging
import uuid

from community_scout.audience.profile import AudienceProfile
from community_scout.audience.scorer import Scorer
from community_scout.config import PipelineConfig
from community_scout.cost import check_budget
from community_scout.models import (
    Community,
    CostEstimate,
    RunReport,
    ScoredCommunity,
    SearchQuery,
    utcnow,
)
from community_scout.providers.base import DiscoveryProvider, EnrichmentProvider, SearchResult

log = logging.getLogger(__name__)


def merge_communities(a: Community, b: Community) -> Community:
    """Combine two records of the same group, keeping the most complete values."""
    primary, secondary = (a, b) if a.details_included or not b.details_included else (b, a)
    update = {
        field: getattr(secondary, field)
        for field in (
            "group_id",
            "description",
            "member_count",
            "posts_per_day",
            "posts_last_month",
            "created_at",
            "snippet",
            "enriched_by",
        )
        if getattr(primary, field) in (None, "") and getattr(secondary, field) not in (None, "")
    }
    if primary.privacy == "unknown" and secondary.privacy != "unknown":
        update["privacy"] = secondary.privacy
    update["locations"] = list(dict.fromkeys([*primary.locations, *secondary.locations]))
    update["categories"] = list(dict.fromkeys([*primary.categories, *secondary.categories]))
    return primary.model_copy(update=update)


def dedupe(communities: list[Community]) -> list[Community]:
    by_key: dict[str, Community] = {}
    alias: dict[str, str] = {}
    for community in communities:
        ids = [community.key, *([community.group_id] if community.group_id else [])]
        existing_key = next((alias[i] for i in ids if i in alias), None)
        if existing_key is None:
            by_key[community.key] = community
            target = community.key
        else:
            by_key[existing_key] = merge_communities(by_key[existing_key], community)
            target = existing_key
        for identifier in ids:
            alias[identifier] = target
    return list(by_key.values())


class Pipeline:
    def __init__(
        self,
        profile: AudienceProfile,
        discovery: DiscoveryProvider,
        enricher: EnrichmentProvider | None,
        config: PipelineConfig,
        *,
        filter_overrides: dict[str, float | int | bool | None] | None = None,
    ) -> None:
        self.profile = profile
        self.discovery = discovery
        self.enricher = enricher
        self.config = config
        self.filter_overrides = filter_overrides or {}
        self.scorer = Scorer(profile)

    def estimate(self, queries: list[SearchQuery], max_items: int) -> CostEstimate:
        estimate = CostEstimate(lines=[self.discovery.estimate_cost(queries, max_items)])
        if self.enricher:
            estimate.lines.append(
                self.enricher.estimate_cost(min(self.config.enrich_top_n, max_items))
            )
        estimate.notes.append(f"{len(queries)} search queries, up to {max_items} candidate groups")
        return estimate

    def run(
        self,
        queries: list[SearchQuery],
        *,
        max_items: int | None = None,
        max_spend_usd: float | None = None,
        dry_run: bool = False,
        force: bool = False,
    ) -> RunReport:
        max_items = max_items or self.config.max_items
        estimate = self.estimate(queries, max_items)
        report = RunReport(
            run_id=uuid.uuid4().hex[:12],
            audience=self.profile.id,
            provider=self.discovery.name,
            enricher=self.enricher.name if self.enricher else None,
            queries=queries,
            estimate=estimate,
            dry_run=dry_run,
        )
        if dry_run:
            report.finished_at = utcnow()
            return report
        if not force and max_spend_usd is not None:
            check_budget(estimate, max_spend_usd)

        min_members = self.filter_overrides.get("min_members")
        if min_members is None:
            min_members = self.config.min_members
        found = self.discovery.search(
            queries,
            max_items=max_items,
            min_members=int(min_members) if min_members else None,
        )
        return self.finish_with_discovery(report, found)

    def finish_with_discovery(self, report: RunReport, found: SearchResult) -> RunReport:
        report.errors.extend(found.warnings)
        candidates = dedupe(found.communities)
        report.candidates = len(candidates)

        if self.enricher and candidates:
            candidates = self._enrich_top(candidates, report)

        report.results, report.dropped = self._filter_and_rank(candidates)
        report.kept = len(report.results)
        report.finished_at = utcnow()
        return report

    def _enrich_top(self, candidates: list[Community], report: RunReport) -> list[Community]:
        assert self.enricher is not None
        pending = [c for c in candidates if not c.details_included]
        if not pending:
            return candidates
        top = [s.community for s in self.scorer.rank(pending)[: self.config.enrich_top_n]]
        enriched = self.enricher.enrich(top)
        report.errors.extend(enriched.warnings)
        report.enriched = sum(1 for c in enriched.communities if c.enriched_by)
        by_key = {c.key: c for c in enriched.communities}
        return [by_key.get(c.key, c) for c in candidates]

    def _filter_and_rank(
        self, candidates: list[Community]
    ) -> tuple[list[ScoredCommunity], dict[str, int]]:
        cfg = self.config
        min_members = self.filter_overrides.get("min_members")
        if min_members is None:
            min_members = cfg.min_members
        min_score = self.filter_overrides.get("min_score")
        if min_score is None:
            min_score = cfg.min_score
        drop_foreign = self.filter_overrides.get("drop_foreign")
        if drop_foreign is None:
            drop_foreign = cfg.drop_foreign

        dropped = {"min_members": 0, "min_score": 0, "foreign": 0}
        kept: list[ScoredCommunity] = []
        for item in self.scorer.rank(candidates):
            members = item.community.member_count
            if members is not None and members < int(min_members):
                dropped["min_members"] += 1
                continue
            if drop_foreign and item.score.us_fit == 0.0:
                dropped["foreign"] += 1
                continue
            if item.score.total < float(min_score):
                dropped["min_score"] += 1
                continue
            kept.append(item)
        kept = kept[: cfg.max_results]
        for index, item in enumerate(kept, start=1):
            item.rank = index
        return kept, dropped
