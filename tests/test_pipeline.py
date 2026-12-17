from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

import pytest

from community_scout.config import load_settings
from community_scout.cost import BudgetExceededError, project_cost
from community_scout.models import Community
from community_scout.pipeline import dedupe, merge_communities
from community_scout.providers import fake
from community_scout.providers.base import SearchResult
from community_scout.service import ScoutService, SearchRequest
from community_scout.storage.exporters import export_results
from community_scout.storage.sqlite import SqliteStore
from tests.conftest import make_settings


def group(**kwargs: object) -> Community:
    defaults: dict[str, object] = {
        "key": "g",
        "name": "Group",
        "url": "https://www.facebook.com/groups/g/",
        "source_provider": "test",
    }
    defaults.update(kwargs)
    return Community.model_validate(defaults)


def test_dedupe_merges_by_key_and_group_id() -> None:
    a = group(key="bassusa", group_id="123", snippet="from search")
    b = group(key="123", member_count=5000, details_included=True, locations=["Texas"])
    c = group(key="other")
    merged = dedupe([a, b, c])
    assert len(merged) == 2
    first = merged[0]
    assert first.member_count == 5000
    assert first.snippet == "from search"
    assert first.locations == ["Texas"]


def test_merge_prefers_detailed_record() -> None:
    search_row = group(name="Search title", member_count=4000)
    detailed = group(name="Real name", member_count=4267, details_included=True)
    assert merge_communities(search_row, detailed).name == "Real name"
    assert merge_communities(detailed, search_row).member_count == 4267


def test_fake_search_end_to_end(service: ScoutService, tmp_path: Path) -> None:
    out = tmp_path / "results.csv"
    report = service.search(SearchRequest())
    export_results(report.results, out)
    assert report.candidates > 15
    assert 0 < report.kept <= report.candidates
    names = [r.community.name for r in report.results]
    assert "UK Carp Fishing" not in names
    assert "Australia 4x4 Off Road" not in names
    assert "Hunting Moms and Ladies Who Hunt" not in names
    assert "Truck Parts Buy Sell Trade" not in names
    assert report.results[0].rank == 1
    scores = [r.score.total for r in report.results]
    assert scores == sorted(scores, reverse=True)

    rows = list(csv.DictReader(out.open()))
    assert len(rows) == report.kept
    assert rows[0]["name"] == names[0]

    assert service.run("latest") is not None
    assert service.runs()[0]["run_id"] == report.run_id
    assert service.top_communities(limit=3)[0]["community"]["name"] == names[0]


def test_dry_run_makes_no_calls_and_saves_nothing(service: ScoutService) -> None:
    report = service.search(SearchRequest(provider="apify", dry_run=True))
    assert report.dry_run
    assert report.candidates == 0
    assert report.estimate.usd_high > 0
    assert service.runs() == []


def test_budget_guard_blocks_expensive_runs(service: ScoutService) -> None:
    request = SearchRequest(provider="apify", max_items=5000, max_spend_usd=1.0)
    with pytest.raises(BudgetExceededError) as info:
        service.search(request)
    assert info.value.estimate.usd_high > 1.0


def test_enrichment_only_touches_top_n(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = make_settings(scout_db_path=str(tmp_path / "db.sqlite"))
    settings.app.pipeline.enrich_top_n = 3
    service = ScoutService(settings)
    original = fake.FakeProvider.search

    def search_rows_only(self: fake.FakeProvider, *args: Any, **kwargs: Any) -> SearchResult:
        result = original(self, *args, **kwargs)
        for c in result.communities:
            c.details_included = False
        return result

    monkeypatch.setattr(fake.FakeProvider, "search", search_rows_only)
    report = service.search(SearchRequest(enricher="fake"))
    assert report.enriched == 3
    assert report.estimate.lines[-1].role == "enrichment"


def test_cost_projection_matches_formula() -> None:
    app = make_settings().app
    apify = project_cost(app, 100, "apify")
    assert apify.lines[0].billable_units == 304
    assert apify.usd_low == pytest.approx(304 * 0.0026, rel=1e-3)
    assert apify.usd_high == pytest.approx(304 * 0.005, rel=1e-3)

    serp = project_cost(app, 100, "serpapi", "scrapecreators")
    discovery, enrichment = serp.lines
    assert discovery.requests == 61
    assert enrichment.requests == 304
    assert serp.usd_low == pytest.approx(61 * 0.01 + 304 * 0.00099, rel=1e-3)


def test_scout_home_resolves_paths_from_any_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = Path.cwd()
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("SCOUT_DB_PATH")
    monkeypatch.setenv("SCOUT_HOME", str(repo))
    settings = load_settings()
    assert settings.app.audiences_dir == repo / "config/audiences"
    assert settings.app.db_path == repo / "data/scout.db"
    names = ScoutService(settings, store=SqliteStore(":memory:")).audiences()
    assert "us_men_35_44" in names
    assert "us_men_east_35_plus" in names
    assert "us_singles_35_plus" in names
    assert len(names) >= 7


def test_report_serializes_to_json(service: ScoutService) -> None:
    report = service.search(SearchRequest(niches=["golf"]))
    data = json.loads(report.model_dump_json())
    assert data["audience"] == "us_men_35_plus"
    assert data["queries"][0]["niche"] == "golf"
