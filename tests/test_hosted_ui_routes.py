from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from community_scout.interfaces.hosted_ui import mount_hosted_ui


def test_get_run_search_redirects_home_instead_of_405() -> None:
    app = FastAPI()
    mount_hosted_ui(app)
    client = TestClient(app)
    response = client.get("/run-search", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/"


def test_dashboard_pages_return_html() -> None:
    app = FastAPI()
    mount_hosted_ui(app)
    client = TestClient(app)
    runs = client.get("/dashboard/runs")
    assert runs.status_code == 200
    assert "Runs" in runs.text
    assert "top-nav" in runs.text
    board = client.get("/dashboard/leaderboard")
    assert board.status_code == 200
    assert "Leaderboard" in board.text
    assert "niche" in board.text.lower()
