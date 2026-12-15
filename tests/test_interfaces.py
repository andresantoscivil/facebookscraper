from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from community_scout.interfaces import api as api_module
from community_scout.interfaces import mcp_server
from community_scout.interfaces.cli import app as cli_app
from community_scout.service import ScoutService

runner = CliRunner()


def test_cli_providers_json() -> None:
    result = runner.invoke(cli_app, ["providers", "--json"])
    assert result.exit_code == 0, result.output
    names = {row["name"] for row in json.loads(result.output)}
    assert {"apify", "serpapi", "brave", "scrapecreators", "fake"} <= names


def test_cli_cost_projection() -> None:
    result = runner.invoke(cli_app, ["cost", "-c", "500", "-p", "apify", "--json"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert data["usd_low"] > 3 and data["usd_high"] < 10


def test_cli_search_and_export(tmp_path: Path) -> None:
    out = tmp_path / "out.json"
    result = runner.invoke(cli_app, ["search", "--yes", "--niche", "fishing", "--export", str(out)])
    assert result.exit_code == 0, result.output
    rows = json.loads(out.read_text())
    assert rows and rows[0]["rank"] == 1

    shown = runner.invoke(cli_app, ["show", "latest", "--json"])
    assert shown.exit_code == 0
    assert json.loads(shown.output)["kept"] == len(rows)


def test_cli_budget_refusal_exit_code() -> None:
    result = runner.invoke(
        cli_app, ["search", "--yes", "-p", "apify", "--max-items", "5000", "--max-spend", "1"]
    )
    assert result.exit_code == 2
    assert "exceeds the budget" in result.output


def test_cli_missing_key_exit_code() -> None:
    result = runner.invoke(cli_app, ["search", "--yes", "-p", "brave", "--max-spend", "100"])
    assert result.exit_code == 2
    assert "BRAVE_SEARCH_API_KEY" in result.output


def test_anonymous_get_root_not_identity_gated(monkeypatch: pytest.MonkeyPatch) -> None:
    """Dashboard HTML is served without the identity header (Grok gate + in-process UI)."""
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.setenv("CURSOR_APP_ID", "app_test")
    from community_scout.interfaces import web as web_module

    web_module.app = web_module._create_app()
    client = TestClient(web_module.app)
    response = client.get("/")
    assert response.status_code == 200
    assert "Sign in and open app" not in response.text
    assert "Run search" in response.text


def test_api_rejects_anonymous_when_deployed(
    service: ScoutService, monkeypatch: pytest.MonkeyPatch
) -> None:
    api_module.app.dependency_overrides[api_module.get_service] = lambda: service
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("CURSOR_APP_ID", "app_test")
    try:
        client = TestClient(api_module.app)
        assert client.get("/audiences", headers={"accept": "application/json"}).status_code == 401
    finally:
        api_module.app.dependency_overrides.clear()


def test_api_search_rejects_arbitrary_file_write_via_body(
    service: ScoutService, tmp_path: Path
) -> None:
    target = tmp_path / "owned.csv"
    api_module.app.dependency_overrides[api_module.get_service] = lambda: service
    try:
        client = TestClient(api_module.app)
        response = client.post(
            "/search",
            json={"niches": ["fishing"], "export_path": str(target)},
        )
        assert response.status_code == 200
        assert not target.exists()
    finally:
        api_module.app.dependency_overrides.clear()


def test_search_ignores_force_from_http(service: ScoutService) -> None:
    service.settings.app.budget.max_spend_usd = 1.0
    api_module.app.dependency_overrides[api_module.get_service] = lambda: service
    try:
        client = TestClient(api_module.app)
        response = client.post(
            "/search",
            json={
                "provider": "apify",
                "max_items": 5000,
                "max_spend_usd": 100,
                "force": True,
                "niches": ["fishing"],
            },
        )
        assert response.status_code == 402
    finally:
        api_module.app.dependency_overrides.clear()


def test_api_endpoints(service: ScoutService) -> None:
    api_module.app.dependency_overrides[api_module.get_service] = lambda: service
    try:
        client = TestClient(api_module.app)
        assert client.get("/health").json()["status"] == "ok"
        assert "us_men_35_plus" in client.get("/audiences").json()

        estimate = client.post("/estimate", json={"provider": "apify", "max_items": 100})
        assert estimate.status_code == 200
        assert estimate.json()["usd_high"] == 0.5

        projection = client.post("/cost-projection", json={"communities": 100, "provider": "apify"})
        assert projection.status_code == 200

        too_expensive = client.post(
            "/search", json={"provider": "apify", "max_items": 5000, "max_spend_usd": 1}
        )
        assert too_expensive.status_code == 402

        found = client.post("/search", json={"niches": ["hunting"]})
        assert found.status_code == 200
        run_id = found.json()["run_id"]
        assert client.get(f"/runs/{run_id}").status_code == 200
        assert client.get("/runs/missing").status_code == 404
        assert client.get("/communities", params={"limit": 5}).json()
        assert client.post("/estimate", json={"niches": ["knitting"]}).status_code == 400
    finally:
        api_module.app.dependency_overrides.clear()


def test_mcp_tools_registered_and_callable(service: ScoutService) -> None:
    mcp_server._service.cache_clear()
    original = mcp_server._service
    mcp_server._service = lambda: service  # type: ignore[assignment]
    try:
        tools = {tool.name for tool in asyncio.run(mcp_server.mcp.list_tools())}
        assert {
            "list_providers",
            "estimate_search",
            "project_cost",
            "search_communities",
            "get_run",
            "top_communities",
        } <= tools
        result = mcp_server.search_communities(niches=["golf"], result_limit=5)
        assert result["kept"] >= 1
        assert len(result["results"]) <= 5
        refused = mcp_server.search_communities(provider="apify", max_items=5000, max_spend_usd=1)
        assert "error" in refused
    finally:
        mcp_server._service = original  # type: ignore[assignment]
