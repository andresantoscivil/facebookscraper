"""MCP server exposing the scout to AI agents (stdio transport).

Register it in an MCP client with the command `scout mcp` (or `python -m
community_scout.interfaces.mcp_server`), run from the repository root.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from mcp.server.mcpserver import MCPServer

from community_scout import __version__
from community_scout.cost import DEFAULT_KEEP_RATIO, BudgetExceededError
from community_scout.models import RunReport
from community_scout.providers.base import ProviderError
from community_scout.service import ScoutService, SearchRequest
from community_scout.storage.exporters import flatten

mcp = MCPServer(
    name="facebook-community-scout",
    version=__version__,
    instructions=(
        "Finds and ranks public Facebook groups for an audience profile (default: US men 35+). "
        "Call estimate_search or project_cost before search_communities; searches with paid "
        "providers spend money and are capped by max_spend_usd."
    ),
)


@lru_cache(maxsize=1)
def _service() -> ScoutService:
    return ScoutService()


def _compact(report: RunReport, limit: int) -> dict[str, Any]:
    return {
        "run_id": report.run_id,
        "audience": report.audience,
        "provider": report.provider,
        "enricher": report.enricher,
        "dry_run": report.dry_run,
        "queries": len(report.queries),
        "candidates": report.candidates,
        "enriched": report.enriched,
        "kept": report.kept,
        "estimate": report.estimate.summary(),
        "warnings": report.errors[:20],
        "results": [flatten(item) for item in report.results[:limit]],
    }


@mcp.tool()
def list_providers() -> list[dict[str, Any]]:
    """List data providers, which one is active and whether its API key is configured."""
    return _service().providers()


@mcp.tool()
def list_audiences() -> list[str]:
    """List audience profile ids (e.g. 'us_men_35_plus')."""
    return _service().audiences()


@mcp.tool()
def estimate_search(
    audience: str | None = None,
    niches: list[str] | None = None,
    locations: list[str] | None = None,
    extra_terms: list[str] | None = None,
    max_queries: int | None = None,
    max_items: int | None = None,
    provider: str | None = None,
    enricher: str | None = None,
) -> dict[str, Any]:
    """Estimate the USD cost of a search. Makes no paid calls. Call this before search."""
    request = SearchRequest(
        audience=audience,
        niches=niches,
        locations=locations,
        extra_terms=extra_terms,
        max_queries=max_queries,
        max_items=max_items,
        provider=provider,
        enricher=enricher,
    )
    return _service().estimate(request).summary()


@mcp.tool()
def project_cost(
    communities: int,
    provider: str | None = None,
    enricher: str | None = None,
    keep_ratio: float = DEFAULT_KEEP_RATIO,
) -> dict[str, Any]:
    """Approximate USD cost of ending up with `communities` ranked Facebook groups."""
    return _service().project(communities, provider, enricher, keep_ratio).summary()


@mcp.tool()
def search_communities(
    audience: str | None = None,
    niches: list[str] | None = None,
    locations: list[str] | None = None,
    extra_terms: list[str] | None = None,
    max_queries: int | None = None,
    max_items: int | None = None,
    provider: str | None = None,
    enricher: str | None = None,
    max_spend_usd: float | None = None,
    dry_run: bool = False,
    result_limit: int = 50,
) -> dict[str, Any]:
    """Discover, score and rank public Facebook groups for an audience.

    Paid providers spend money: the run is refused when the high estimate exceeds
    `max_spend_usd` (default from settings). Use dry_run=True to plan without calls.
    """
    request = SearchRequest(
        audience=audience,
        niches=niches,
        locations=locations,
        extra_terms=extra_terms,
        max_queries=max_queries,
        max_items=max_items,
        provider=provider,
        enricher=enricher,
        max_spend_usd=max_spend_usd,
        dry_run=dry_run,
    )
    try:
        report = _service().search(request, allow_force=False)
    except BudgetExceededError as exc:
        return {"error": str(exc), "estimate": exc.estimate.summary()}
    except ProviderError as exc:
        return {"error": str(exc)}
    return _compact(report, result_limit)


@mcp.tool()
def list_runs(limit: int = 20) -> list[dict[str, Any]]:
    """List previous runs, newest first."""
    return _service().runs(limit)


@mcp.tool()
def get_run(run_id: str = "latest", result_limit: int = 50) -> dict[str, Any]:
    """Get the ranked results of a run ('latest' by default)."""
    report = _service().run(run_id)
    if report is None:
        return {"error": f"Run '{run_id}' not found"}
    return _compact(report, result_limit)


@mcp.tool()
def top_communities(limit: int = 50, min_score: float = 0.0) -> list[dict[str, Any]]:
    """Best communities found across all runs, by score."""
    return _service().top_communities(limit, min_score)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
