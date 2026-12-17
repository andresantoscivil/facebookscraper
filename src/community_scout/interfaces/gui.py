"""Desktop UI for Facebook Community Scout (NiceGUI).

Install the GUI extra: `pip install -e ".[gui]"`, then run `scout ui` or `scout-gui`.
"""

from __future__ import annotations

import asyncio
import html
import inspect
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from fastapi import FastAPI

from community_scout import __version__
from community_scout.cost import BudgetExceededError
from community_scout.models import CostEstimate, RunReport
from community_scout.providers.base import ProviderError
from community_scout.service import ScoutService, SearchRequest
from community_scout.storage.exporters import export_flat_rows, flatten

ALL_SAVED_GRID_LIMIT = 20_000

HINT_AUDIENCE = (
    "Perfil pronto define como os grupos são pontuados (idade, gênero, palavras boas/ruins). "
    "Escolha na lista ou digite o id do arquivo em config/audiences. "
    "Para buscar assuntos livres, use “Seus termos” abaixo."
)
HINT_NICHES = (
    "Atalhos da lista: cada nicho gera várias buscas automaticamente. "
    "Selecione vários, digite um novo e Enter para adicionar, ou deixe vazio "
    "(todos os nichos do perfil, ou só seus termos se preencheu o campo de texto)."
)
HINT_EXTRA_TERMS = (
    "Um termo por linha (também aceita vírgula). "
    "Ex.: pickleball miami | grupo reforma casa | fishing charter texas. "
    "A Apify/Google buscam exatamente isso — não fique preso aos nichos da lista."
)
HINT_LOCATIONS = (
    "Opcional: uma região por linha (cidade, estado ou país). "
    "Cada termo de busca é combinado com cada região. "
    "Vazio = usa as regiões padrão do perfil de audiência."
)
HINT_MIN_SCORE = (
    "Nota mínima (0-100) para manter na lista. Padrão 35. "
    "Temas novos (namoro, nicho custom): tente 20 para ver mais grupos."
)
HINT_MIN_MEMBERS = (
    "Ignora grupos com contagem conhecida abaixo disso. Padrão 1000. "
    "Comunidades pequenas de nicho: tente 200-500."
)
HINT_INCLUDE_NON_US = (
    "Marcado = não remove grupos só por sinais de fora dos EUA. "
    "Desmarcado = mantém foco EUA (recomendado para homens americanos)."
)


class GuiState:
    def __init__(self) -> None:
        self.service = ScoutService()
        self.last_report: RunReport | None = None
        self.last_estimate: CostEstimate | None = None


STATE = GuiState()

DISCOVERY = ["fake", "apify", "serpapi", "brave"]
ENRICHERS = ["none", "scrapecreators", "fake"]

COLUMN_DEFS = [
    {"field": "rank", "headerName": "#", "width": 60, "pinned": "left"},
    {"field": "score", "headerName": "Score", "width": 80},
    {"field": "name", "headerName": "Group", "flex": 2, "minWidth": 180},
    {
        "field": "member_count",
        "headerName": "Members",
        "width": 110,
        "valueFormatter": "params.value != null ? params.value.toLocaleString() : '?'",
    },
    {"field": "posts_per_day", "headerName": "Posts/day", "width": 100},
    {"field": "privacy", "headerName": "Privacy", "width": 90},
    {"field": "matched_niches", "headerName": "Niches", "flex": 1, "minWidth": 120},
    {"field": "url", "headerName": "URL", "flex": 2, "minWidth": 200},
]


def _niche_options() -> list[str]:
    return [n.name for n in STATE.service.audience().niches]


def _all_saved_grid_rows(service: ScoutService) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for rank, row in enumerate(service.top_communities(ALL_SAVED_GRID_LIMIT, 0.0), start=1):
        c = row["community"]
        s = row.get("score") or {}
        rows.append(
            {
                "rank": rank,
                "score": row.get("best_score", s.get("total", 0)),
                "name": c.get("name", ""),
                "url": c.get("url", ""),
                "member_count": c.get("member_count"),
                "posts_per_day": c.get("posts_per_day"),
                "privacy": c.get("privacy"),
                "matched_niches": "; ".join(s.get("matched_niches") or []),
            }
        )
    return rows


def _run_search(
    service: ScoutService,
    req: SearchRequest,
    *,
    allow_force: bool,
    enforce_daily_budget: bool,
) -> RunReport:
    """Call ``ScoutService.search``, dropping kwargs the installed package lacks."""
    params = inspect.signature(service.search).parameters
    kwargs: dict[str, bool] = {}
    if allow_force and "allow_force" in params:
        kwargs["allow_force"] = True
    if enforce_daily_budget and "enforce_daily_budget" in params:
        kwargs["enforce_daily_budget"] = True
    call_req = req
    if allow_force and "allow_force" not in params and not req.force:
        call_req = req.model_copy(update={"force": True})
    return service.search(call_req, **kwargs)


def _parse_line_terms(raw: str | None, *, limit: int = 200) -> list[str]:
    if not raw or not raw.strip():
        return []
    terms: list[str] = []
    seen: set[str] = set()
    for part in re.split(r"[\n,;]+", raw):
        term = part.strip()
        if not term:
            continue
        key = term.lower()
        if key in seen:
            continue
        seen.add(key)
        terms.append(term[:200])
        if len(terms) >= limit:
            break
    return terms


def _resolve_search_topics(
    niche_values: list[str] | None,
    extra_terms_text: str,
    known_niches: set[str],
) -> tuple[list[str] | None, list[str] | None]:
    selected = list(niche_values or [])
    from_list = [n for n in selected if n in known_niches]
    typed_extra = [n for n in selected if n not in known_niches]
    merged_extra = _parse_line_terms(extra_terms_text) + typed_extra
    if from_list:
        niches: list[str] | None = from_list
    elif merged_extra:
        niches = []
    else:
        niches = None
    extra: list[str] | None = merged_extra or None
    return niches, extra


def _build_request(
    audience: str,
    provider: str,
    enricher: str,
    max_items: int,
    max_spend: float,
    max_queries: int | None,
    niche_values: list[str],
    dry_run: bool,
    force: bool,
    *,
    extra_terms_text: str = "",
    locations_text: str = "",
    known_niches: set[str] | None = None,
    min_score: float | None = None,
    min_members: int | None = None,
    drop_foreign: bool | None = None,
) -> SearchRequest:
    enricher_val = None if enricher == "none" else enricher
    known = known_niches if known_niches is not None else set(_niche_options())
    niches, extra_terms = _resolve_search_topics(niche_values, extra_terms_text, known)
    locations = _parse_line_terms(locations_text) or None
    return SearchRequest(
        audience=audience or None,
        provider=provider,
        enricher=enricher_val,
        max_items=max_items,
        max_spend_usd=max_spend,
        max_queries=max_queries or None,
        niches=niches,
        locations=locations,
        extra_terms=extra_terms,
        min_score=min_score,
        min_members=min_members,
        drop_foreign=drop_foreign,
        dry_run=dry_run,
        force=force,
    )


def _label_with_hint(text: str, hint: str) -> None:
    from nicegui import ui

    with ui.row().classes("items-center gap-1 w-full"):
        ui.label(text).classes("text-sm font-medium")
        ui.icon("help_outline", size="xs").classes("cursor-help text-gray-400").tooltip(hint)


def _queries_preview_html(queries: list[Any]) -> str:
    if not queries:
        return (
            "<p class='text-sm text-gray-500'>"
            "Nenhuma query gerada — use termos de busca ou nichos.</p>"
        )
    items = "".join(
        f"<li><code>{html.escape(getattr(q, 'text', str(q)))}</code></li>" for q in queries[:50]
    )
    extra = ""
    if len(queries) > 50:
        extra = f"<li class='text-gray-500'>+ {len(queries) - 50} mais…</li>"
    return (
        f"<p class='text-sm font-medium mt-2'>Queries ({len(queries)}):</p>"
        f"<ul class='list-disc ml-4 text-sm max-h-48 overflow-y-auto'>{items}{extra}</ul>"
    )


def _dropped_line(dropped: dict[str, int]) -> str:
    if not dropped or sum(dropped.values()) == 0:
        return ""
    parts: list[str] = []
    if dropped.get("min_score"):
        parts.append(f"nota baixa {dropped['min_score']}")
    if dropped.get("min_members"):
        parts.append(f"poucos membros {dropped['min_members']}")
    if dropped.get("foreign"):
        parts.append(f"fora EUA {dropped['foreign']}")
    return f" Descartados: {', '.join(parts)}." if parts else ""


def _estimate_html(est: CostEstimate) -> str:
    lines = "".join(
        f"<li><b>{line.provider}</b> ({line.role}): "
        f"${line.usd_low:.2f} - ${line.usd_high:.2f} "
        f"({line.requests} calls)</li>"
        for line in est.lines
    )
    notes = "".join(f"<li class='text-gray-500'>{n}</li>" for n in est.notes)
    return (
        f"<p class='text-lg font-medium'>${est.usd_low:.2f} - ${est.usd_high:.2f} USD</p>"
        f"<ul class='list-disc ml-4'>{lines}</ul>"
        f"<ul class='list-disc ml-4 text-sm'>{notes}</ul>"
    )


def _prepare_nicegui_argv() -> None:
    # NiceGUI re-executes sys.argv[0] on requests; must not point at the Typer `scout` entry.
    script = str(Path(__file__).resolve())
    sys.argv = [script]


def _build_dashboard(*, hosted: bool) -> None:
    budget_cap = STATE.service.settings.app.budget.max_spend_usd
    from nicegui import ui

    ui.add_head_html(
        """
        <style>
          body { background: #0f1419; }
          .scout-card { background: #1a2332; border-radius: 12px; }
          .provider-ok { color: #4ade80; }
          .provider-miss { color: #f87171; }
        </style>
        """
    )

    @ui.refreshable
    def provider_badges() -> None:
        with ui.row().classes("w-full gap-2 flex-wrap items-center"):
            for row in STATE.service.providers():
                if row["role"] != "discovery":
                    continue
                css = "provider-ok" if row["configured"] else "provider-miss"
                active = " ring-2 ring-blue-400" if row["active"] else ""
                icon = "✓" if row["configured"] else "○"
                ui.badge(f"{icon} {row['name']}", color="dark").classes(css + active).tooltip(
                    row["description"]
                )
            if STATE.service.settings.secrets.apify_token:
                try:
                    from community_scout.providers.apify import ApifyProvider
                    from community_scout.providers.registry import create_discovery

                    apify = create_discovery("apify", STATE.service.settings, STATE.service.http)
                    if isinstance(apify, ApifyProvider):
                        usage = apify.account_usage()
                        used = usage["used_usd"]
                        limit = usage["limit_usd"]
                        label = f"Apify ${used:.2f} / ${limit:.2f} mês"
                        badge = ui.badge(label, color="dark").classes("provider-ok")
                        if limit and used >= limit * 0.9:
                            badge.tooltip(
                                "Saldo Apify baixo — recarregue billing no console Apify"
                            )
                except Exception:
                    pass

    def grid_rows(report: RunReport | None, scope: str) -> list[dict[str, Any]]:
        if scope == "all":
            return _all_saved_grid_rows(STATE.service)
        return [flatten(item) for item in (report.results if report else [])]

    def refresh_grid(report: RunReport | None = None) -> None:
        report = STATE.last_report if report is None else report
        scope = str(results_scope.value)
        rows = grid_rows(report, scope)
        grid.options["rowData"] = rows
        grid.update()

    known_niche_names = set(_niche_options())

    def _request_from_form(*, force: bool) -> SearchRequest:
        return _build_request(
            audience_select.value,
            provider_select.value,
            enricher_select.value,
            int(max_items.value),
            float(max_spend.value),
            int(max_queries.value) if max_queries.value else None,
            list(niche_select.value or []),
            dry_run.value,
            force,
            extra_terms_text=extra_terms_input.value or "",
            locations_text=locations_input.value or "",
            known_niches=known_niche_names,
            min_score=float(min_score_input.value),
            min_members=int(min_members_input.value),
            drop_foreign=not include_non_us.value,
        )

    async def do_estimate() -> None:
        estimate_card.clear()
        try:
            req = _request_from_form(force=False)

            def plan() -> tuple[list[Any], CostEstimate]:
                return STATE.service.search_plan(req)

            queries, est = await asyncio.to_thread(plan)
            STATE.last_estimate = est
            with estimate_card:
                ui.html(_estimate_html(est), sanitize=False)
                ui.html(_queries_preview_html(queries), sanitize=False)
                if req.provider == "apify" and est.usd_high > 0:
                    try:
                        from community_scout.providers.apify import ApifyProvider
                        from community_scout.providers.registry import create_discovery

                        apify = create_discovery(
                            "apify", STATE.service.settings, STATE.service.http
                        )
                        if isinstance(apify, ApifyProvider):
                            usage = apify.account_usage()
                            left = usage["limit_usd"] - usage["used_usd"]
                            if left < est.usd_high:
                                ui.label(
                                    "Apify: saldo pode não cobrir esta busca — recarregue antes."
                                ).classes("text-amber-400 text-sm mt-2")
                    except Exception:
                        pass
        except Exception as exc:
            ui.notify(str(exc), type="negative")

    async def do_search() -> None:
        search_btn.disable()
        apify_run = provider_select.value == "apify" and not dry_run.value
        if apify_run:
            status_line.set_text("In progress — Apify search running…")
        try:
            req = _request_from_form(force=force_budget.value)
            if req.dry_run:
                est = await asyncio.to_thread(STATE.service.estimate, req)
                STATE.last_estimate = est
                estimate_card.clear()
                with estimate_card:
                    ui.label("Dry run — no API calls").classes("text-amber-400 font-medium")
                    ui.html(_estimate_html(est), sanitize=False)
                ui.notify(f"Planned {len(est.notes)} constraints; see estimate panel.", type="info")
                return
            allow_force = (not hosted) and force_budget.value
            report = await asyncio.to_thread(
                _run_search,
                STATE.service,
                req,
                allow_force=allow_force,
                enforce_daily_budget=hosted,
            )
            STATE.last_report = report
            refresh_grid(report)
            total_saved = STATE.service.saved_community_count()
            if results_scope.value == "all":
                status_line.set_text(
                    f"Run {report.run_id}: +{report.kept} groups saved. "
                    f"List: {len(grid_rows(report, 'all'))} of {total_saved} unique on disk."
                )
            else:
                drop_msg = _dropped_line(report.dropped)
                status_line.set_text(
                    f"Run {report.run_id}: {report.kept} kept of {report.candidates} candidates "
                    f"({report.provider}{' + ' + report.enricher if report.enricher else ''})."
                    f"{drop_msg} "
                    f'All {total_saved} saved: use "All saved groups" for cumulative list.'
                )
            for warning in report.errors[:5]:
                ui.notify(warning, type="warning", multi=True)
            ui.notify(f"Found {report.kept} ranked groups", type="positive")
            refresh_history()
        except BudgetExceededError as exc:
            ui.notify(str(exc), type="negative", close_button=True)
        except ProviderError as exc:
            ui.notify(str(exc), type="negative", close_button=True)
        except Exception as exc:
            ui.notify(str(exc), type="negative")
        finally:
            search_btn.enable()

    def export_csv() -> None:
        rows: list[dict[str, Any]] = list(grid.options.get("rowData") or [])
        if not rows and STATE.last_report and STATE.last_report.results:
            rows = [flatten(item) for item in STATE.last_report.results]
        if not rows:
            ui.notify("No results to export", type="warning")
            return
        exports = STATE.service.settings.app.exports_dir
        exports.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
        tag = (
            "all-saved"
            if results_scope.value == "all"
            else (STATE.last_report.run_id if STATE.last_report else "export")
        )
        path = exports / f"scout-{tag}-{stamp}.csv"
        export_flat_rows(rows, path)
        ui.notify(f"Saved {path}", type="positive", close_button=True)

    @ui.refreshable
    def history_table() -> None:
        runs = STATE.service.runs(15)
        columns = [
            {"name": "run_id", "label": "Run", "field": "run_id", "align": "left"},
            {"name": "started_at", "label": "Started", "field": "started_at"},
            {"name": "provider", "label": "Provider", "field": "provider"},
            {"name": "kept", "label": "Kept", "field": "kept"},
            {"name": "usd_high", "label": "Est. max $", "field": "usd_high"},
        ]
        rows = [{**r, "usd_high": f"{r['usd_high']:.2f}"} for r in runs]

        async def load_run(run_id: str) -> None:
            report = STATE.service.run(run_id)
            if report:
                STATE.last_report = report
                refresh_grid(report)
                status_line.set_text(f"Loaded run {run_id} ({report.kept} groups)")
                ui.notify(f"Loaded run {run_id}", type="info")

        table = ui.table(columns=columns, rows=rows, row_key="run_id").classes("w-full")

        def on_history_click(e: Any) -> None:
            row = e.args[1]
            asyncio.create_task(load_run(str(row["run_id"])))  # noqa: RUF006

        table.on("rowClick", on_history_click)

    def refresh_history() -> None:
        history_table.refresh()

    # --- Layout ---
    with ui.header().classes("bg-slate-900 text-white px-4 py-2 items-center"):
        ui.label("Facebook Community Scout").classes("text-h6 font-bold")
        ui.space()
        ui.label(f"v{__version__}").classes("text-caption text-gray-400")

    with ui.column().classes("w-full max-w-7xl mx-auto p-4 gap-4"):
        provider_badges()
        if hosted:
            with ui.card().classes("scout-card w-full p-3"):
                ui.label("Cloud dashboard").classes("text-subtitle2 text-blue-300")
                ui.markdown(
                    "Sample data works with no setup. For live Facebook search, add API keys in "
                    "**Apps → App Secrets** for this app (not a `.env` file). "
                    "Set `SCOUT_PROVIDER` to `apify`, `serpapi`, or `brave`."
                )

        with ui.tabs().classes("w-full") as tabs:
            search_tab = ui.tab("Search")
            history_tab = ui.tab("History")
            top_tab = ui.tab("Leaderboard")

        with ui.tab_panels(tabs, value=search_tab).classes("w-full scout-card p-4"):
            with ui.tab_panel(search_tab):
                with ui.row().classes("w-full gap-4 flex-wrap"):
                    with ui.column().classes("min-w-72 gap-2 flex-grow"):
                        auds = STATE.service.audiences()
                        default_aud: str | None = STATE.service.settings.app.default_audience
                        if default_aud not in auds:
                            default_aud = auds[0] if auds else None
                        _label_with_hint("Audience", HINT_AUDIENCE)
                        audience_select = ui.select(
                            auds,
                            value=default_aud,
                            with_input=True,
                        ).classes("w-full")
                        provider_select = ui.select(
                            DISCOVERY,
                            value=STATE.service.settings.app.provider,
                            label="Discovery provider",
                        ).classes("w-full")
                        provider_mode = ui.label("").classes("w-full text-sm text-gray-400")

                        def _sync_provider_mode() -> None:
                            p = provider_select.value or "fake"
                            messages = {
                                "fake": "Sample mode: offline demo data.",
                                "apify": "Apify mode: live Facebook groups (this run uses Apify).",
                                "serpapi": "SerpApi mode: web search for Facebook groups.",
                                "brave": "Brave mode: web search for Facebook groups.",
                            }
                            text = messages.get(p, "")
                            provider_mode.set_text(text)
                            provider_mode.classes(
                                "text-blue-300" if p == "apify" else "text-gray-400",
                                remove="text-blue-300 text-gray-400",
                            )

                        provider_select.on_value_change(lambda _e: _sync_provider_mode())
                        _sync_provider_mode()
                        enricher_select = ui.select(
                            ENRICHERS,
                            value=STATE.service.settings.app.enricher or "none",
                            label="Enricher",
                        ).classes("w-full")
                        _label_with_hint("Interesses (lista pronta)", HINT_NICHES)
                        niche_select = ui.select(
                            _niche_options(),
                            multiple=True,
                            with_input=True,
                            new_value_mode="add",
                        ).classes("w-full")
                        _label_with_hint("Seus termos de busca", HINT_EXTRA_TERMS)
                        extra_terms_input = (
                            ui.textarea(
                                placeholder=(
                                    "Um termo por linha, ex.:\n"
                                    "pickleball florida\n"
                                    "grupo pesca esportiva\n"
                                    "home gym men over 40"
                                )
                            )
                            .props("rows=4")
                            .classes("w-full")
                        )
                        _label_with_hint("Regiões (opcional)", HINT_LOCATIONS)
                        locations_input = (
                            ui.textarea(
                                placeholder=("Uma por linha, ex.:\nFlorida\nTexas\nUnited States")
                            )
                            .props("rows=3")
                            .classes("w-full")
                        )
                        pipe = STATE.service.settings.app.pipeline
                        _label_with_hint("Nota mínima", HINT_MIN_SCORE)
                        min_score_input = ui.number(
                            value=pipe.min_score,
                            min=0,
                            max=100,
                            step=5,
                        ).classes("w-full")
                        _label_with_hint("Mínimo de membros", HINT_MIN_MEMBERS)
                        min_members_input = ui.number(
                            value=pipe.min_members,
                            min=0,
                            max=1_000_000,
                            step=50,
                        ).classes("w-full")
                        include_non_us = ui.checkbox(
                            "Incluir grupos sem sinal claro de EUA",
                            value=not pipe.drop_foreign,
                        ).tooltip(HINT_INCLUDE_NON_US)
                        max_items = ui.number(
                            "Max candidate groups",
                            value=STATE.service.settings.app.pipeline.max_items,
                            min=10,
                            max=10000,
                            step=10,
                        ).classes("w-full")
                        max_queries = ui.number(
                            "Max search queries (0 = all)",
                            value=0,
                            min=0,
                            max=500,
                            step=1,
                        ).classes("w-full")
                        max_spend = ui.number(
                            "Budget cap (USD)",
                            value=budget_cap,
                            min=0,
                            max=budget_cap,
                            step=0.5,
                        ).classes("w-full")
                        dry_run = ui.checkbox("Dry run (estimate only, no API calls)")
                        if hosted:
                            force_budget = ui.checkbox("Ignore budget cap", value=False)
                            force_budget.set_visibility(False)
                        else:
                            force_budget = ui.checkbox("Ignore budget cap")

                    with ui.column().classes("min-w-64 gap-2"):
                        ui.label("Cost estimate").classes("text-subtitle1")
                        estimate_card = ui.column().classes("scout-card p-3 min-h-24")
                        with ui.row().classes("gap-2"):
                            ui.button("Estimate", on_click=do_estimate, icon="calculate")
                            search_btn = ui.button(
                                "Search",
                                on_click=do_search,
                                icon="search",
                                color="primary",
                            )
                            ui.button("Export CSV", on_click=export_csv, icon="download")

                results_scope = ui.select(
                    {
                        "all": "All saved groups on this PC (keeps growing)",
                        "current": "This run only",
                    },
                    value="all" if not hosted else "current",
                    label="Results list",
                ).classes("w-full max-w-md mt-2")

                def on_scope_change() -> None:
                    refresh_grid()
                    if results_scope.value == "all":
                        n = STATE.service.saved_community_count()
                        status_line.set_text(
                            f"All saved groups in scout.db ({n} unique, by score)."
                        )
                    elif STATE.last_report:
                        status_line.set_text(
                            f"Run {STATE.last_report.run_id}: "
                            f"{STATE.last_report.kept} groups on screen."
                        )

                results_scope.on_value_change(on_scope_change)

                status_line = ui.label(
                    "New searches save to data/scout.db; this list defaults to all saved groups."
                    if not hosted
                    else "Run a search to see ranked groups."
                ).classes("text-caption text-gray-400 mt-2")
                grid = ui.aggrid(
                    {
                        "columnDefs": COLUMN_DEFS,
                        "rowData": [],
                        "pagination": True,
                        "paginationPageSize": 25,
                        "domLayout": "autoHeight",
                        "defaultColDef": {"sortable": True, "filter": True, "resizable": True},
                    }
                ).classes("w-full mt-4")
                if not hosted and STATE.service.saved_community_count() > 0:
                    refresh_grid()

            with ui.tab_panel(history_tab):
                ui.label("Click a row to load results in the Search tab.").classes(
                    "text-caption mb-2"
                )
                history_table()

            with ui.tab_panel(top_tab):

                @ui.refreshable
                def top_table() -> None:
                    rows = []
                    for row in STATE.service.top_communities(50):
                        c = row["community"]
                        rows.append(
                            {
                                "score": f"{row['best_score']:.1f}",
                                "name": c["name"],
                                "members": c.get("member_count") or "?",
                                "url": c["url"],
                            }
                        )
                    ui.table(
                        columns=[
                            {"name": "score", "label": "Score", "field": "score"},
                            {"name": "name", "label": "Group", "field": "name", "align": "left"},
                            {"name": "members", "label": "Members", "field": "members"},
                            {"name": "url", "label": "URL", "field": "url", "align": "left"},
                        ],
                        rows=rows,
                        row_key="url",
                    ).classes("w-full")

                with ui.row().classes("w-full items-center"):
                    ui.label("Best groups across all runs").classes("text-subtitle1")
                    ui.button("Refresh", icon="refresh", on_click=top_table.refresh)
                top_table()


def mount_dashboard_on(fastapi_app: FastAPI, *, hosted: bool = False) -> None:
    """Attach the NiceGUI dashboard to an existing FastAPI app (hosted deploy)."""
    _prepare_nicegui_argv()
    from nicegui import ui

    @ui.page("/")
    def scout_dashboard() -> None:
        _build_dashboard(hosted=hosted)

    ui.run_with(
        fastapi_app,
        title="Facebook Community Scout",
        favicon="🎣",
        dark=True,
        show_welcome_message=False,
    )


def run_gui(
    *,
    native: bool = True,
    host: str = "127.0.0.1",
    port: int = 8765,
    hosted: bool = False,
) -> None:
    _prepare_nicegui_argv()
    from nicegui import ui

    _build_dashboard(hosted=hosted)
    ui.run(
        title="Facebook Community Scout",
        native=native,
        host=host,
        port=port,
        reload=False,
        show=not native,
        favicon="🎣",
        dark=True,
    )


def main() -> None:
    run_gui(native=True)


if __name__ == "__main__":
    # NiceGUI may re-exec this file; keep the block free of CLI parsing.
    run_gui(native=True)
