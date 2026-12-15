from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import typer
from rich.console import Console
from rich.table import Table

from community_scout.audience.query_builder import build_queries
from community_scout.config import load_settings
from community_scout.cost import DEFAULT_KEEP_RATIO, BudgetExceededError
from community_scout.models import CostEstimate, RunReport
from community_scout.providers.base import ProviderError
from community_scout.storage.exporters import export_results
from community_scout.service import ScoutService, SearchRequest

app = typer.Typer(
    help="Discover and rank public Facebook groups for a target audience.",
    no_args_is_help=True,
    add_completion=False,
)
console = Console()

NicheOpt = typer.Option(None, "--niche", "-n", help="Niche name (repeatable)")
LocationOpt = typer.Option(None, "--location", "-l", help="Location added to terms (repeatable)")
TermOpt = typer.Option(None, "--term", "-t", help="Extra free-text search term (repeatable)")
AudienceOpt = typer.Option(None, "--audience", "-a", help="Audience profile id")
MaxQueriesOpt = typer.Option(None, "--max-queries", help="Cap on generated search queries")
MaxItemsOpt = typer.Option(None, "--max-items", help="Candidate groups to fetch")
ProviderOpt = typer.Option(None, "--provider", "-p", help="apify | serpapi | brave | fake")
EnricherOpt = typer.Option(None, "--enricher", "-e", help="scrapecreators | fake | none")
JsonOpt = typer.Option(False, "--json", help="Print machine-readable JSON")


def _service(ctx: typer.Context) -> ScoutService:
    if not isinstance(ctx.obj, ScoutService):
        ctx.obj = ScoutService(load_settings(ctx.meta.get("config_path")))
    return ctx.obj


def _print_json(data: Any) -> None:
    typer.echo(json.dumps(data, indent=2, default=str))


def _print_estimate(estimate: CostEstimate) -> None:
    table = Table(title="Cost estimate (USD)")
    for column in ("provider", "role", "requests", "billable", "low", "high", "free allowance"):
        table.add_column(column)
    for line in estimate.lines:
        table.add_row(
            line.provider,
            line.role,
            str(line.requests),
            f"{line.billable_units} {line.unit}{'es' if line.unit.endswith('h') else 's'}",
            f"${line.usd_low:.2f}",
            f"${line.usd_high:.2f}",
            line.free_allowance or "-",
        )
    console.print(table)
    console.print(f"Total: [bold]${estimate.usd_low:.2f} - ${estimate.usd_high:.2f}[/bold]")
    for note in estimate.notes:
        console.print(f"[dim]{note}[/dim]")


def _print_results(report: RunReport, limit: int) -> None:
    table = Table(
        title=f"Run {report.run_id}: {report.kept} kept of {report.candidates} candidates"
    )
    for column in ("#", "score", "name", "members", "posts/day", "privacy", "niches", "url"):
        table.add_column(column, overflow="fold")
    for item in report.results[:limit]:
        c = item.community
        table.add_row(
            str(item.rank),
            f"{item.score.total:.1f}",
            c.name,
            f"{c.member_count:,}" if c.member_count else "?",
            f"{c.posts_per_day:g}" if c.posts_per_day is not None else "?",
            c.privacy,
            ", ".join(item.score.matched_niches[:3]),
            c.url,
        )
    console.print(table)
    for error in report.errors[:10]:
        console.print(f"[yellow]warning:[/yellow] {error}")


def _request(**kwargs: Any) -> SearchRequest:
    return SearchRequest(**{k: v for k, v in kwargs.items() if v not in (None, [])})


@app.callback()
def main(
    ctx: typer.Context,
    config: Path | None = typer.Option(None, "--config", help="Path to settings.yaml"),
) -> None:
    ctx.meta["config_path"] = config


@app.command()
def providers(ctx: typer.Context, as_json: bool = JsonOpt) -> None:
    """List providers and whether their API key is configured."""
    rows = _service(ctx).providers()
    if as_json:
        _print_json(rows)
        return
    table = Table(title="Providers")
    for column in ("name", "role", "active", "configured", "env var", "description"):
        table.add_column(column)
    for row in rows:
        table.add_row(
            row["name"],
            row["role"],
            "yes" if row["active"] else "",
            "yes" if row["configured"] else "[red]no[/red]",
            row["env_var"] or "-",
            row["description"],
        )
    console.print(table)


@app.command()
def audiences(ctx: typer.Context) -> None:
    """List available audience profiles."""
    for name in _service(ctx).audiences():
        typer.echo(name)


@app.command()
def queries(
    ctx: typer.Context,
    audience: str | None = AudienceOpt,
    niche: list[str] | None = NicheOpt,
    location: list[str] | None = LocationOpt,
    term: list[str] | None = TermOpt,
    max_queries: int | None = MaxQueriesOpt,
    as_json: bool = JsonOpt,
) -> None:
    """Show the search queries an audience profile generates."""
    profile = _service(ctx).audience(audience)
    built = build_queries(profile, niche or None, location or None, term or None, max_queries)
    if as_json:
        _print_json([q.model_dump() for q in built])
        return
    for query in built:
        typer.echo(f"[{query.niche or 'extra'}] {query.text}")
    typer.echo(f"{len(built)} queries")


@app.command()
def estimate(
    ctx: typer.Context,
    audience: str | None = AudienceOpt,
    niche: list[str] | None = NicheOpt,
    location: list[str] | None = LocationOpt,
    term: list[str] | None = TermOpt,
    max_queries: int | None = MaxQueriesOpt,
    max_items: int | None = MaxItemsOpt,
    provider: str | None = ProviderOpt,
    enricher: str | None = EnricherOpt,
    as_json: bool = JsonOpt,
) -> None:
    """Estimate the cost of a search without making paid calls."""
    result = _service(ctx).estimate(
        _request(
            audience=audience,
            niches=niche,
            locations=location,
            extra_terms=term,
            max_queries=max_queries,
            max_items=max_items,
            provider=provider,
            enricher=enricher,
        )
    )
    if as_json:
        _print_json(result.summary())
    else:
        _print_estimate(result)


@app.command()
def cost(
    ctx: typer.Context,
    communities: int = typer.Option(..., "--communities", "-c", help="Ranked groups wanted"),
    provider: str | None = ProviderOpt,
    enricher: str | None = EnricherOpt,
    keep_ratio: float = typer.Option(DEFAULT_KEEP_RATIO, help="Share of candidates kept"),
    as_json: bool = JsonOpt,
) -> None:
    """Project the cost of ending up with N ranked communities."""
    result = _service(ctx).project(communities, provider, enricher, keep_ratio)
    if as_json:
        _print_json(result.summary())
    else:
        _print_estimate(result)


@app.command()
def search(
    ctx: typer.Context,
    audience: str | None = AudienceOpt,
    niche: list[str] | None = NicheOpt,
    location: list[str] | None = LocationOpt,
    term: list[str] | None = TermOpt,
    max_queries: int | None = MaxQueriesOpt,
    max_items: int | None = MaxItemsOpt,
    provider: str | None = ProviderOpt,
    enricher: str | None = EnricherOpt,
    export: Path | None = typer.Option(None, "--export", help="Write .csv/.json/.jsonl"),
    max_spend: float | None = typer.Option(None, "--max-spend", help="Budget for this run (USD)"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Plan and estimate only"),
    force: bool = typer.Option(False, "--force", help="Ignore the budget cap"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip the confirmation prompt"),
    show: int = typer.Option(25, "--show", help="Rows to print"),
    as_json: bool = JsonOpt,
) -> None:
    """Discover, score and rank groups. Shows the estimate and asks before paid calls."""
    service = _service(ctx)
    request = _request(
        audience=audience,
        niches=niche,
        locations=location,
        extra_terms=term,
        max_queries=max_queries,
        max_items=max_items,
        provider=provider,
        enricher=enricher,
        max_spend_usd=max_spend,
        dry_run=dry_run,
        force=force,
    )
    planned = service.estimate(request)
    if not as_json:
        _print_estimate(planned)
    if (
        not dry_run
        and not yes
        and planned.usd_high > 0
        and not typer.confirm("Proceed with paid API calls?")
    ):
        raise typer.Abort()

    try:
        report = service.search(request, allow_force=force)
        if export is not None:
            export_results(report.results, export)
    except (BudgetExceededError, ProviderError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=2) from exc

    if as_json:
        _print_json(report.model_dump(mode="json"))
        return
    if report.dry_run:
        console.print(f"Dry run: {len(report.queries)} queries planned, no calls made.")
        return
    _print_results(report, show)
    if export:
        console.print(f"Exported {report.kept} rows to {export}")


@app.command()
def runs(ctx: typer.Context, limit: int = 20, as_json: bool = JsonOpt) -> None:
    """List previous runs."""
    rows = _service(ctx).runs(limit)
    if as_json:
        _print_json(rows)
        return
    table = Table(title="Runs")
    for column in (
        "run_id",
        "started_at",
        "audience",
        "provider",
        "candidates",
        "kept",
        "est. max $",
    ):
        table.add_column(column)
    for row in rows:
        table.add_row(
            row["run_id"],
            row["started_at"],
            row["audience"],
            row["provider"],
            str(row["candidates"]),
            str(row["kept"]),
            f"{row['usd_high']:.2f}",
        )
    console.print(table)


@app.command()
def show(
    ctx: typer.Context,
    run_id: str = typer.Argument("latest"),
    limit: int = 50,
    as_json: bool = JsonOpt,
) -> None:
    """Show the ranked results of a run ('latest' by default)."""
    report = _service(ctx).run(run_id)
    if report is None:
        console.print(f"[red]Run '{run_id}' not found[/red]")
        raise typer.Exit(code=1)
    if as_json:
        _print_json(report.model_dump(mode="json"))
    else:
        _print_results(report, limit)


@app.command()
def export(
    ctx: typer.Context,
    path: Path = typer.Argument(..., help="Output file (.csv, .json or .jsonl)"),
    run_id: str = typer.Option("latest", "--run", help="Run id"),
) -> None:
    """Export a run's results to a file."""
    report = _service(ctx).run(run_id)
    if report is None:
        console.print(f"[red]Run '{run_id}' not found[/red]")
        raise typer.Exit(code=1)
    written = export_results(report.results, path)
    typer.echo(f"Wrote {written}")


@app.command()
def top(
    ctx: typer.Context,
    limit: int = 50,
    min_score: float = 0.0,
    as_json: bool = JsonOpt,
) -> None:
    """Best communities across all runs."""
    rows = _service(ctx).top_communities(limit, min_score)
    if as_json:
        _print_json(rows)
        return
    table = Table(title="Top communities")
    for column in ("score", "name", "members", "url"):
        table.add_column(column, overflow="fold")
    for row in rows:
        c = row["community"]
        members = f"{c['member_count']:,}" if c.get("member_count") else "?"
        table.add_row(f"{row['best_score']:.1f}", c["name"], members, c["url"])
    console.print(table)


@app.command()
def api(
    host: str = typer.Option("127.0.0.1", help="Bind host"),
    port: int = typer.Option(8000, help="Bind port"),
) -> None:
    """Serve the HTTP API (OpenAPI docs at /docs)."""
    import uvicorn

    uvicorn.run("community_scout.interfaces.api:app", host=host, port=port)


@app.command()
def ui(
    native: bool = typer.Option(True, "--native/--browser", help="Native window or browser tab"),
    host: str = typer.Option("127.0.0.1", help="Bind host (browser mode)"),
    port: int = typer.Option(8765, help="Port"),
) -> None:
    """Launch the desktop UI (requires the `gui` extra: pip install -e \".[gui]\")."""
    try:
        from community_scout.interfaces.gui import run_gui
    except ImportError as exc:
        console.print(
            "[red]GUI dependencies missing.[/red] Install with: "
            '[bold]pip install -e ".[gui]"[/bold]'
        )
        raise typer.Exit(code=1) from exc
    run_gui(native=native, host=host, port=port)


@app.command()
def mcp() -> None:
    """Run the MCP server over stdio for AI agents."""
    from community_scout.interfaces.mcp_server import main as mcp_main

    mcp_main()


if __name__ == "__main__":
    app()
