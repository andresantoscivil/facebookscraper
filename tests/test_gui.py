from __future__ import annotations

import pytest

pytest.importorskip("nicegui")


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
