from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from community_scout.interfaces import hosted_ui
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


def test_home_requires_explicit_niche_in_form(monkeypatch) -> None:
    app = FastAPI()
    mount_hosted_ui(app)
    client = TestClient(app)
    home = client.get("/")
    assert "Escolha um nicho" in home.text
    assert "Todos os nichos (busca ampla)" in home.text
    assert home.text.count('value="" selected disabled') >= 1


def test_apify_hosted_rejects_broad_search_without_niche(monkeypatch) -> None:
    monkeypatch.setattr(hosted_ui, "is_grok_hosted", lambda: True)
    app = FastAPI()
    mount_hosted_ui(app)
    client = TestClient(app)
    response = client.post(
        "/run-search",
        data={
            "audience": "",
            "provider": "apify",
            "niche": "",
            "max_spend": "5",
        },
    )
    assert response.status_code == 200
    assert "geralzona" in response.text.lower() or "escolha um nicho" in response.text.lower()


def test_apify_hosted_rejects_all_niches_option(monkeypatch) -> None:
    monkeypatch.setattr(hosted_ui, "is_grok_hosted", lambda: True)
    app = FastAPI()
    mount_hosted_ui(app)
    client = TestClient(app)
    response = client.post(
        "/run-search",
        data={
            "audience": "",
            "provider": "apify",
            "niche": "__all__",
            "max_spend": "5",
        },
    )
    assert response.status_code == 200
    assert "ampla" in response.text.lower() or "nicho" in response.text.lower()


def test_results_csv_requires_valid_run_id() -> None:
    app = FastAPI()
    mount_hosted_ui(app)
    client = TestClient(app)
    bad = client.get("/run-search/results.csv?run_id=not-valid")
    assert bad.status_code == 400
    missing = client.get("/run-search/results.csv?run_id=abcd1234abcd")
    assert missing.status_code == 404


def test_apify_hosted_accepts_custom_terms_only(monkeypatch) -> None:
    monkeypatch.setattr(hosted_ui, "is_grok_hosted", lambda: True)
    app = FastAPI()
    mount_hosted_ui(app)
    client = TestClient(app)

    response = client.post(
        "/run-search",
        data={
            "audience": "",
            "provider": "apify",
            "niche": "__none__",
            "extra_terms": "pickleball miami\nrunning club",
            "max_spend": "5",
        },
    )
    assert response.status_code == 200
    assert "escolha um nicho da lista" not in response.text.lower()
