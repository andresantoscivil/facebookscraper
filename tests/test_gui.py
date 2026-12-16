from __future__ import annotations

import pytest

pytest.importorskip("nicegui")


def test_resolve_search_topics_custom_only() -> None:
    from community_scout.interfaces.gui import _resolve_search_topics

    niches, extra = _resolve_search_topics([], "pickleball\nfishing", {"fishing", "golf"})
    assert niches == []
    assert extra == ["pickleball", "fishing"]


def test_resolve_search_topics_typed_niche_becomes_extra() -> None:
    from community_scout.interfaces.gui import _resolve_search_topics

    niches, extra = _resolve_search_topics(["my hobby", "fishing"], "", {"fishing"})
    assert niches == ["fishing"]
    assert extra == ["my hobby"]


def test_gui_helpers_build_request() -> None:
    from community_scout.interfaces.gui import (
        STATE,
        _build_request,
        _estimate_html,
        _niche_options,
    )
    from community_scout.models import CostEstimate, CostLine

    assert len(_niche_options()) == len(STATE.service.audience().niches)
    req = _build_request("us_men_35_plus", "fake", "none", 50, 5.0, 10, ["fishing"], False, False)
    assert req.provider == "fake"
    assert req.niches == ["fishing"]
    line = CostLine(
        provider="fake",
        role="discovery",
        requests=1,
        billable_units=10,
        unit="group",
        usd_low=0,
        usd_high=0,
    )
    html = _estimate_html(CostEstimate(lines=[line]))
    assert "USD" in html


def test_run_gui_imports() -> None:
    from community_scout.interfaces.gui import run_gui

    assert callable(run_gui)


def test_run_search_tolerates_legacy_service_signature(monkeypatch: pytest.MonkeyPatch) -> None:
    from community_scout.interfaces.gui import _run_search
    from community_scout.service import ScoutService, SearchRequest

    svc = ScoutService()
    req = SearchRequest(provider="fake", dry_run=True)

    real_search = ScoutService.search

    def legacy_search(self, request, *, enforce_daily_budget=False):
        return real_search(
            self, request, allow_force=False, enforce_daily_budget=enforce_daily_budget
        )

    monkeypatch.setattr(ScoutService, "search", legacy_search)

    report = _run_search(svc, req, allow_force=True, enforce_daily_budget=False)
    assert report.dry_run


def test_all_saved_grid_rows_shape() -> None:
    from community_scout.interfaces.gui import _all_saved_grid_rows
    from community_scout.models import (
        Community,
        CostEstimate,
        RunReport,
        ScoreBreakdown,
        ScoredCommunity,
    )
    from community_scout.service import ScoutService
    from community_scout.storage.sqlite import SqliteStore

    store = SqliteStore(":memory:")
    svc = ScoutService(store=store)
    score = ScoreBreakdown(
        popularity=10,
        activity=10,
        niche_fit=10,
        us_fit=10,
        audience_fit=10,
        openness=10,
        penalty=0,
        total=80.0,
        matched_niches=["fishing"],
    )
    report = RunReport(
        run_id="r1",
        audience="test",
        provider="fake",
        enricher=None,
        queries=[],
        estimate=CostEstimate(),
        results=[
            ScoredCommunity(
                rank=1,
                community=Community(
                    key="g1",
                    name="Group One",
                    url="https://facebook.com/groups/1",
                    source_provider="fake",
                    source_query="q",
                ),
                score=score,
            )
        ],
    )
    store.save_run(report)
    rows = _all_saved_grid_rows(svc)
    assert len(rows) == 1
    assert rows[0]["name"] == "Group One"


def test_run_search_tolerates_oldest_service_signature(monkeypatch: pytest.MonkeyPatch) -> None:
    from community_scout.interfaces.gui import _run_search
    from community_scout.models import CostEstimate, RunReport
    from community_scout.service import ScoutService, SearchRequest

    svc = ScoutService()
    req = SearchRequest(provider="fake", dry_run=True, force=False)
    captured: dict[str, bool] = {}

    def bare_search(self, request: SearchRequest) -> RunReport:
        captured["force"] = request.force
        return RunReport(
            run_id="legacy",
            audience="test",
            provider="fake",
            enricher=None,
            queries=[],
            estimate=CostEstimate(),
            dry_run=True,
        )

    monkeypatch.setattr(ScoutService, "search", bare_search)

    report = _run_search(svc, req, allow_force=True, enforce_daily_budget=True)
    assert report.dry_run
    assert captured["force"] is True
