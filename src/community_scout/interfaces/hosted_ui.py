"""Server-rendered dashboard for serverless hosting (no NiceGUI / WebSockets)."""

from __future__ import annotations

import asyncio
import html
import logging
import re
from datetime import datetime
from functools import lru_cache
from typing import Any
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo

from fastapi import FastAPI, Form, Query
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from community_scout.cost import (
    BudgetExceededError,
    DailyRunLimitExceededError,
)
from community_scout.hosting import is_grok_hosted
from community_scout.models import RunReport, ScoredCommunity
from community_scout.providers.base import ProviderError
from community_scout.service import ScoutService, SearchRequest
from community_scout.storage.exporters import export_results_csv_bytes

logger = logging.getLogger(__name__)

_ALLOWED_PROVIDERS = frozenset({"fake", "apify", "serpapi", "brave"})
_HOSTED_APIFY_MAX_ITEMS = 40
_HOSTED_APIFY_MAX_QUERIES = 10
_HOSTED_MAX_EXTRA_TERMS = 5
_EXTRA_TERMS_SEP = "|"
_APIFY_POLL_REFRESH_SECONDS = 3
_SCOUT_RUN_ID = re.compile(r"^[a-f0-9]{12}$")
_APIFY_RUN_ID = re.compile(r"^[A-Za-z0-9]{8,32}$")
_PROVIDER_LABELS: tuple[tuple[str, str], ...] = (
    ("fake", "fake (sample, free)"),
    ("apify", "apify (live groups)"),
    ("serpapi", "serpapi"),
    ("brave", "brave"),
)

_STYLE = """
body{font-family:system-ui;background:#0f1419;color:#e2e8f0;margin:0;padding:1rem}
main{max-width:56rem;margin:0 auto}
.card{background:#1a2332;border-radius:12px;padding:1rem;margin:1rem 0}
label{display:block;margin-top:.75rem;font-size:.875rem;color:#94a3b8}
input,select,button{font:inherit;padding:.5rem;border-radius:8px;border:1px solid #334155;
background:#0f1419;color:#e2e8f0}
button{background:#2563eb;border-color:#2563eb;cursor:pointer;margin-top:1rem}
button:hover{background:#1d4ed8}
table{width:100%;border-collapse:collapse;font-size:.875rem;margin-top:1rem}
th,td{border-bottom:1px solid #334155;padding:.5rem;text-align:left}
th{color:#94a3b8;font-weight:600}
a{color:#60a5fa}
.error{color:#f87171}
.ok{color:#4ade80}
.muted{color:#94a3b8;font-size:.875rem}
.warn{color:#fbbf24;font-size:.875rem}
.row{display:flex;flex-wrap:wrap;gap:1rem}
.row>*{flex:1;min-width:12rem}
a.ext{word-break:break-all}
.meta{font-size:.875rem;margin:.25rem 0}
.provider-banner{padding:.75rem;border-radius:8px;margin-top:.75rem;font-size:.875rem}
.provider-banner.fake{background:#1f2937;border:1px solid #4b5563;color:#e2e8f0}
.provider-banner.apify{background:#172554;border:1px solid #3b82f6;color:#bfdbfe}
.provider-banner.serpapi,.provider-banner.brave{
background:#1e293b;border:1px solid #64748b;color:#e2e8f0}
.loading-overlay{position:fixed;inset:0;background:rgba(15,20,25,.88);display:flex;
align-items:center;justify-content:center;z-index:9999}
.loading-overlay[hidden]{display:none!important}
.progress-card{text-align:center;padding:2rem 2.5rem;background:#1a2332;border-radius:12px;
border:1px solid #334155;max-width:22rem}
.spinner{width:3rem;height:3rem;border:4px solid #334155;border-top-color:#60a5fa;
border-radius:50%;animation:scout-spin .75s linear infinite;margin:0 auto 1rem}
@keyframes scout-spin{to{transform:rotate(360deg)}}
.progress-title{font-size:1.125rem;font-weight:600;margin:0 0 .5rem}
.site-header{margin-bottom:1.25rem}
.site-header h1{font-size:1.35rem;margin:0 0 .75rem;font-weight:700}
.top-nav{display:flex;flex-wrap:wrap;gap:.5rem}
.nav-link{padding:.4rem .9rem;border-radius:999px;text-decoration:none;font-size:.875rem;
border:1px solid #334155;color:#94a3b8;background:#1a2332}
.nav-link:hover{border-color:#60a5fa;color:#e2e8f0}
.nav-link.active{background:#2563eb;border-color:#2563eb;color:#fff}
.kpi-row{display:flex;flex-wrap:wrap;gap:.75rem;margin:.75rem 0}
.kpi{background:#0f1419;border:1px solid #334155;border-radius:10px;padding:.5rem .85rem;
font-size:.8rem;color:#94a3b8}
.kpi b{color:#e2e8f0;font-size:1rem}
.table-wrap{overflow-x:auto}
table.data tbody tr:hover{background:rgba(96,165,250,.06)}
table.data tbody tr.clickable{cursor:pointer}
table.data.striped tbody tr:nth-child(even){background:rgba(15,20,25,.5)}
.footer-note{font-size:.75rem;color:#64748b;margin:2rem 0 1rem;text-align:center}
.filter-bar{display:flex;flex-wrap:wrap;gap:1rem;align-items:flex-end;margin-bottom:1rem}
.filter-bar label{margin-top:0}
.btn-secondary{background:#334155;border-color:#475569;margin-top:0}
.count-pill{font-size:.8rem;color:#94a3b8;margin:.5rem 0}
"""
_NAV_TABS: tuple[tuple[str, str, str], ...] = (
    ("search", "/", "Search"),
    ("runs", "/dashboard/runs", "Runs"),
    ("leaderboard", "/dashboard/leaderboard", "Leaderboard"),
)
_HOSTED_DB_NOTE = (
    "Histórico desta sessão do servidor; pode sumir após cold start ou novo deploy. "
    "Baixe o CSV da run para guardar na planilha."
)

_RESULTS_FILTER_SCRIPT = """
(function(){
  const sel=document.getElementById("niche-filter");
  const tbody=document.getElementById("results-body");
  const count=document.getElementById("results-count");
  if(!sel||!tbody)return;
  function apply(){
    const want=(sel.value||"").toLowerCase();
    let shown=0;
    const total=tbody.querySelectorAll("tr").length;
    tbody.querySelectorAll("tr").forEach(function(tr){
      const raw=tr.getAttribute("data-niches")||"";
      const ok=!want||raw.toLowerCase().split("|").includes(want);
      tr.hidden=!ok;
      if(ok)shown+=1;
    });
    if(count)count.textContent="Mostrando "+shown+" de "+total+" grupos";
  }
  sel.addEventListener("change",apply);
  apply();
})();
"""

_SPINNER_BLOCK = """<div class="spinner" role="status" aria-label="Loading"></div>
<p class="progress-title">In progress</p>"""

_HOSTED_FORM_SCRIPT = """
(function(){
  const form=document.getElementById("scout-form");
  const sel=document.getElementById("provider-select");
  const notice=document.getElementById("provider-notice");
  const overlay=document.getElementById("loading-overlay");
  const dry=document.getElementById("dry-run");
  const niche=document.getElementById("niche-select");
  const msgs={
    fake:"Modo fake: dados de amostra, sem cobrança Apify.",
    apify:"Modo Apify: escolha um nicho. Sem nicho = busca ampla em todos os tópicos.",
    serpapi:"Modo SerpApi: busca em grupos publicados no Facebook.",
    brave:"Modo Brave: busca em grupos publicados no Facebook."
  };
  function updateNotice(){
    if(!sel||!notice)return;
    const v=sel.value;
    notice.textContent=msgs[v]||"";
    notice.className="provider-banner "+v;
    notice.hidden=!msgs[v];
  }
  if(sel){sel.addEventListener("change",updateNotice);updateNotice();}
  if(form&&overlay){
    form.addEventListener("submit",function(ev){
      const extra=document.getElementById("extra-terms");
      if(sel&&sel.value==="apify"&&dry&&!dry.checked){
        const hasNiche=niche&&niche.value&&niche.value!=="";
        const hasExtra=extra&&extra.value.trim().length>0;
        if(!hasNiche&&!hasExtra){
          ev.preventDefault();
          alert("No Apify: escolha um nicho da lista OU escreva termos em \"Seus termos\".");
          niche.focus();
          return;
        }
        overlay.hidden=false;
      }
    });
  }
})();
"""


@lru_cache(maxsize=1)
def _service() -> ScoutService:
    return ScoutService()


def _nav(active: str) -> str:
    links = []
    for key, href, label in _NAV_TABS:
        css = "nav-link active" if key == active else "nav-link"
        links.append(f'<a class="{css}" href="{href}">{html.escape(label)}</a>')
    return f'<nav class="top-nav" aria-label="Dashboard">{"".join(links)}</nav>'


def _format_run_time(iso: str) -> str:
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=ZoneInfo("UTC"))
        return dt.astimezone(ZoneInfo("America/Sao_Paulo")).strftime("%d/%m/%Y %H:%M")
    except (ValueError, TypeError):
        return str(iso)


def _niche_options_html(names: list[str], *, selected: str = "") -> str:
    opts = '<option value="">Todos os nichos</option>'
    for name in names:
        sel = " selected" if name == selected else ""
        opts += f'<option value="{html.escape(name)}"{sel}>{html.escape(name)}</option>'
    return opts


def _search_niche_options_html(names: list[str]) -> str:
    """Search form: no pre-selected 'all niches' — Apify requires an explicit niche."""
    opts = (
        '<option value="" selected disabled>Escolha um nicho</option>'
        '<option value="__none__">Só meus termos (sem nicho pronto)</option>'
        '<option value="__all__">Todos os nichos (busca ampla)</option>'
    )
    for name in names:
        opts += f'<option value="{html.escape(name)}">{html.escape(name)}</option>'
    return opts


def _default_form_provider(app_provider: str) -> str:
    if app_provider in _ALLOWED_PROVIDERS:
        return app_provider
    return "fake"


def _provider_select_options(selected: str) -> str:
    return "".join(
        f'<option value="{html.escape(value)}"'
        f"{' selected' if value == selected else ''}>{html.escape(label)}</option>"
        for value, label in _PROVIDER_LABELS
    )


def _provider_configured(svc: ScoutService, name: str) -> bool:
    for row in svc.providers():
        if row.get("name") == name and row.get("role") == "discovery":
            return bool(row.get("configured"))
    return False


def _group_link_html(community_url: str, *, name: str, group_key: str, provider: str) -> str:
    if provider == "fake" or group_key.startswith("sample-"):
        search = f"https://www.facebook.com/search/groups/?q={quote(name)}"
        return (
            '<span class="muted">sample</span> '
            f'<a href="{html.escape(search)}" target="_blank" rel="noopener noreferrer">'
            f"Search Facebook</a>"
        )
    url = html.escape(community_url)
    return f'<a class="ext" href="{url}" target="_blank" rel="noopener noreferrer">{url}</a>'


def _results_intro(provider: str, *, sample_names: bool) -> str:
    if provider == "fake":
        return (
            '<p class="warn">This run used <b>fake</b> (demo data). Names like '
            "&quot;Bass Fishing USA&quot; are samples — not live Apify results.</p>"
            '<p class="muted">Use <b>Search Facebook</b> per row, or submit the form with '
            "<b>apify</b> selected for real group URLs.</p>"
        )
    if sample_names:
        return (
            '<p class="warn">Results look like sample data but the run was labeled '
            f"<b>{html.escape(provider)}</b>. Check APIFY_TOKEN and run warnings below.</p>"
        )
    return (
        '<p class="muted">Open links in your browser (Facebook login may be required). '
        "Private groups often show a join/login page instead of the feed.</p>"
    )


def _run_meta(report: object) -> str:
    from community_scout.models import RunReport

    assert isinstance(report, RunReport)
    warn_html = ""
    if report.errors:
        items = "".join(f"<li>{html.escape(e)}</li>" for e in report.errors[:10])
        warn_html = f'<ul class="warn">{items}</ul>'
    enricher = report.enricher or "none"
    return (
        f'<p class="meta">Discovery: <b>{html.escape(report.provider)}</b>'
        f" · enricher: <b>{html.escape(enricher)}</b>"
        f" · {report.candidates} candidates → {report.kept} ranked</p>{warn_html}"
    )


def _render_results_body(report: RunReport, niche_names: list[str]) -> str:
    row_parts: list[str] = []
    all_niches: set[str] = set()
    for item in report.results:
        all_niches.update(item.score.matched_niches)
    filter_niches = sorted(all_niches) or niche_names
    for item in report.results:
        link = _group_link_html(
            item.community.url,
            name=item.community.name,
            group_key=item.community.key,
            provider=report.provider,
        )
        niche_attr = "|".join(item.score.matched_niches)
        niches_cell = html.escape(", ".join(item.score.matched_niches) or "—")
        row_parts.append(
            f'<tr data-niches="{html.escape(niche_attr)}">'
            f"<td>{item.rank}</td><td>{item.score.total:.1f}</td>"
            f"<td>{html.escape(item.community.name)}</td>"
            f"<td>{niches_cell}</td>"
            f"<td>{item.community.member_count or '?'}</td>"
            f"<td>{link}</td></tr>"
        )
    rows = "".join(row_parts)
    sample_names = any(item.community.key.startswith("sample-") for item in report.results[:5])
    total = len(report.results)
    return f"""<div class="card"><h2>Results</h2>
{_run_meta(report)}
{_results_intro(report.provider, sample_names=sample_names)}
<p>Run <code>{html.escape(report.run_id)}</code>
<a class="btn-secondary" style="margin-left:.75rem"
 href="/run-search/results.csv?run_id={quote(report.run_id)}">Baixar CSV (planilha)</a></p>
<div class="filter-bar">
<label>Filtrar nicho
<select id="niche-filter">{_niche_options_html(filter_niches)}</select></label>
</div>
<p id="results-count" class="count-pill">Mostrando {total} de {total} grupos</p>
<div class="table-wrap"><table class="data striped"><thead><tr>
<th>#</th><th>Score</th><th>Group</th><th>Nichos</th><th>Members</th><th>Link</th>
</tr></thead>
<tbody id="results-body">{rows}</tbody></table></div></div>"""


def _niches_from_form(niche: str) -> list[str] | None:
    if not niche or niche == "__all__":
        return None
    if niche == "__none__":
        return []
    return [niche]


def _parse_extra_terms(raw: str) -> list[str]:
    if not raw.strip():
        return []
    parts = re.split(r"[\n,;]+", raw)
    terms: list[str] = []
    seen: set[str] = set()
    for part in parts:
        term = part.strip()
        if not term:
            continue
        key = term.lower()
        if key in seen:
            continue
        seen.add(key)
        terms.append(term[:200])
        if len(terms) >= _HOSTED_MAX_EXTRA_TERMS:
            break
    return terms


def _extra_terms_query_value(terms: list[str]) -> str:
    return _EXTRA_TERMS_SEP.join(terms)


def _extra_terms_from_query(raw: str) -> list[str]:
    if not raw.strip():
        return []
    return [t.strip() for t in raw.split(_EXTRA_TERMS_SEP) if t.strip()][:_HOSTED_MAX_EXTRA_TERMS]


def _niche_label_from_form(niche: str, extra_terms: list[str]) -> str:
    if niche == "__all__":
        return "Todos os nichos (busca ampla)"
    if niche == "__none__" or (not niche and extra_terms):
        preview = ", ".join(extra_terms[:3])
        if len(extra_terms) > 3:
            preview += "…"
        return f"Termos customizados ({preview})"
    if not niche:
        return "—"
    return niche


def _search_request_from_form(
    *,
    audience: str,
    provider: str,
    niche: str,
    extra_terms: list[str],
    max_spend: float,
    dry_run: bool,
) -> SearchRequest:
    hosted_apify = provider == "apify" and is_grok_hosted()
    return SearchRequest(
        audience=audience or None,
        provider=provider,
        niches=_niches_from_form(niche),
        extra_terms=extra_terms or None,
        max_spend_usd=max_spend,
        max_items=_HOSTED_APIFY_MAX_ITEMS if hosted_apify else 150,
        max_queries=_HOSTED_APIFY_MAX_QUERIES if hosted_apify else None,
        enricher="none" if hosted_apify else None,
        dry_run=dry_run,
    )


def _apify_poll_query(
    *,
    run: str,
    sid: str,
    audience: str,
    niche: str,
    extra_terms: list[str],
    max_spend: float,
) -> str:
    params: dict[str, str | float] = {
        "run": run,
        "sid": sid,
        "audience": audience,
        "niche": niche,
        "max_spend": max_spend,
        "provider": "apify",
    }
    if extra_terms:
        params["extra"] = _extra_terms_query_value(extra_terms)
    return urlencode(params)


def _apify_waiting_html(
    *,
    status: str,
    sid: str,
    run: str,
    poll_path: str,
    niche_label: str,
) -> str:
    return f"""<div class="card progress-card" style="max-width:none;margin:1rem auto">
{_SPINNER_BLOCK}
<p class="muted">Nicho: <b>{html.escape(niche_label)}</b></p>
<p class="muted">Apify status: <b>{html.escape(status)}</b></p>
<p class="muted">Atualizando a cada {_APIFY_POLL_REFRESH_SECONDS}s. Buscas completas costumam
levar 1-5 minutos.</p>
<p class="meta">Scout <code>{html.escape(sid)}</code> · Apify <code>{html.escape(run)}</code></p>
<p><a href="{html.escape(poll_path)}">Atualizar agora</a> · <a href="/">Cancelar</a></p></div>"""


def _page(
    body: str,
    *,
    title: str = "Facebook Community Scout",
    active_tab: str = "search",
    refresh_seconds: int | None = None,
    extra_script: str | None = None,
) -> HTMLResponse:
    refresh_meta = ""
    if refresh_seconds:
        refresh_meta = f'<meta http-equiv="refresh" content="{refresh_seconds}"/>'
    scripts = []
    if extra_script:
        scripts.append(extra_script)
    if 'id="niche-filter"' in body:
        scripts.append(_RESULTS_FILTER_SCRIPT)
    script_block = "".join(f"<script>{s}</script>" for s in scripts)
    doc = f"""<!DOCTYPE html>
<html lang="pt-BR"><head><meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
{refresh_meta}
<title>{html.escape(title)}</title>
<style>{_STYLE}</style></head><body><main>
<header class="site-header">
<h1>Facebook Community Scout</h1>
{_nav(active_tab)}
</header>
{body}
<p class="footer-note">{html.escape(_HOSTED_DB_NOTE)}</p>
</main>{script_block}</body></html>"""
    return HTMLResponse(doc, headers={"cache-control": "private, no-store"})


def _render_runs_body(runs: list[dict[str, Any]]) -> str:
    if not runs:
        return """<div class="card"><h2>Runs</h2>
<p class="muted">Nenhuma busca salva nesta instância ainda.</p>
<p><a href="/">Fazer uma busca</a></p></div>"""
    rows = []
    for row in runs:
        rid = html.escape(str(row["run_id"]))
        run_id = str(row["run_id"])
        url = f"/run-search/results?run_id={quote(run_id)}"
        csv_url = f"/run-search/results.csv?run_id={quote(run_id)}"
        rows.append(
            "<tr>"
            f"<td>{html.escape(_format_run_time(str(row['started_at'])))}</td>"
            f'<td><a href="{html.escape(url)}"><code>{rid}</code></a></td>'
            f"<td>{html.escape(str(row['audience']))}</td>"
            f"<td>{html.escape(str(row['provider']))}</td>"
            f"<td>{row['candidates']} → {row['kept']}</td>"
            f"<td>${float(row['usd_high']):.2f}</td>"
            f'<td><a href="{html.escape(csv_url)}">CSV</a></td></tr>'
        )
    return f"""<div class="card"><h2>Runs</h2>
<div class="kpi-row"><span class="kpi">Total <b>{len(runs)}</b></span></div>
<div class="table-wrap"><table class="data striped"><thead><tr>
<th>Quando</th><th>Run</th><th>Audience</th><th>Provider</th><th>Resultado</th>
<th>Custo est.</th><th>Planilha</th>
</tr></thead><tbody>{"".join(rows)}</tbody></table></div></div>"""


def _render_leaderboard_body(
    rows: list[dict[str, Any]],
    *,
    niche: str,
    min_score: float,
    niche_names: list[str],
) -> str:
    row_html: list[str] = []
    for row in rows:
        comm: dict[str, Any] = row["community"]
        score: dict[str, Any] = row["score"]
        best = float(row.get("best_score", score["total"]))
        name = str(comm["name"])
        prov = str(comm.get("source_provider") or "fake")
        link = _group_link_html(
            str(comm["url"]),
            name=name,
            group_key=str(comm["key"]),
            provider=prov,
        )
        niches = html.escape(", ".join(score.get("matched_niches") or []) or "—")
        row_html.append(
            f"<tr><td>{best:.1f}</td>"
            f"<td>{html.escape(name)}</td>"
            f"<td>{comm.get('member_count') or '?'}</td>"
            f"<td>{niches}</td>"
            f"<td>{html.escape(str(comm.get('privacy', '?')))}</td>"
            f"<td>{link}</td></tr>"
        )
    empty = (
        '<p class="muted">Nenhum grupo com esses filtros. Rode uma busca na página Search.</p>'
        if not row_html
        else ""
    )
    table = ""
    if row_html:
        table = f"""<div class="table-wrap"><table class="data striped"><thead><tr>
<th>Score</th><th>Group</th><th>Members</th><th>Nichos</th><th>Privacy</th><th>Link</th>
</tr></thead><tbody>{"".join(row_html)}</tbody></table></div>"""
    return f"""<div class="card"><h2>Leaderboard</h2>
<p><a class="btn-secondary" href="/dashboard/leaderboard.csv?niche={quote(niche)}"
>Exportar leaderboard CSV</a></p>
<form class="filter-bar" method="get" action="/dashboard/leaderboard">
<label>Nicho <select name="niche" onchange="this.form.submit()">
{_niche_options_html(niche_names, selected=niche)}</select></label>
<label>Min score <input type="number" name="min_score" min="0" max="100" step="1"
 value="{min_score:.0f}"/></label>
<button type="submit" class="btn-secondary">Filtrar</button>
</form>
<div class="kpi-row"><span class="kpi">Grupos <b>{len(row_html)}</b></span>
<span class="kpi">Min score <b>{min_score:.0f}</b></span></div>
{empty}{table}</div>"""


def mount_hosted_ui(app: FastAPI) -> None:
    @app.get("/ready", include_in_schema=False)
    def ready() -> dict[str, str]:
        return {"status": "ready"}

    svc = _service()
    audiences = svc.audiences()
    default_audience = svc.settings.app.default_audience
    if default_audience not in audiences:
        default_audience = audiences[0] if audiences else ""

    niche_names = (
        [n.name for n in svc.audience(default_audience or None).niches] if audiences else []
    )

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def home() -> HTMLResponse:
        aud_opts = "".join(
            f'<option value="{html.escape(a)}"'
            f"{' selected' if a == default_audience else ''}>{html.escape(a)}</option>"
            for a in audiences
        )
        form_provider = _default_form_provider(svc.settings.app.provider)
        apify_ok = _provider_configured(svc, "apify")
        key_note = (
            '<span class="ok">APIFY_TOKEN is set.</span>'
            if apify_ok
            else (
                '<span class="warn">APIFY_TOKEN missing — Apify runs will fail until you add '
                "it in App Secrets.</span>"
            )
        )
        latest = svc.run("latest")
        latest_link = ""
        if latest:
            latest_link = (
                f'<p><a href="/run-search/results?run_id={quote(latest.run_id)}">'
                "Ver última run</a></p>"
            )
        body = f"""
<div class="card">
<p class="ok">Signed in via Grok Build.</p>
{latest_link}
<p class="muted">The <b>Provider</b> dropdown is what runs each search. App Secret
<code>SCOUT_PROVIDER</code> only pre-selects that dropdown (now:
<b>{html.escape(form_provider)}</b>). {key_note}</p>
<div id="loading-overlay" class="loading-overlay" hidden>
<div class="progress-card">
{_SPINNER_BLOCK}
<p class="muted">Iniciando busca Apify…</p>
</div>
</div>
<form method="post" action="/run-search" id="scout-form">
<div class="row">
<div><label>Audience</label><select name="audience">{aud_opts}</select></div>
<div><label>Provider</label>
<select name="provider" id="provider-select" aria-describedby="provider-notice">
{_provider_select_options(form_provider)}
</select>
<div id="provider-notice" class="provider-banner fake" hidden></div>
</div>
</div>
<label>Nicho (lista pronta)</label>
<select name="niche" id="niche-select">
{_search_niche_options_html(niche_names)}
</select>
<label>Seus termos de busca</label>
<textarea name="extra_terms" id="extra-terms" rows="3"
 placeholder="Um termo por linha, ex.: pickleball miami&#10;grupos de corrida 40+"></textarea>
<p class="muted">A Apify busca o que você digitar aqui — não é limitada aos nichos da lista.
No hosted, até {_HOSTED_MAX_EXTRA_TERMS} termos; pode combinar nicho + termos extras.
&quot;Só meus termos&quot; ou só este campo (sem nicho pronto).</p>
<label>Max spend (USD)</label>
<input type="number" name="max_spend" step="0.5" min="0"
 value="{svc.settings.app.budget.max_spend_usd}"/>
<label><input type="checkbox" name="dry_run" value="1" id="dry-run"/>
 Dry run only (estimate, no API calls)</label>
<button type="submit" id="run-submit">Run search</button>
</form>
</div>"""
        return _page(body, extra_script=_HOSTED_FORM_SCRIPT, active_tab="search")

    @app.get("/dashboard/runs", response_class=HTMLResponse, include_in_schema=False)
    def dashboard_runs() -> HTMLResponse:
        runs = svc.runs(50)
        return _page(_render_runs_body(runs), active_tab="runs")

    @app.get("/dashboard/leaderboard", response_class=HTMLResponse, include_in_schema=False)
    def dashboard_leaderboard(
        niche: str = "",
        min_score: float = Query(35.0, ge=0, le=100),
        limit: int = Query(100, ge=1, le=200),
    ) -> HTMLResponse:
        rows = svc.leaderboard(niche=niche or None, min_score=min_score, limit=limit)
        body = _render_leaderboard_body(
            rows,
            niche=niche,
            min_score=min_score,
            niche_names=niche_names,
        )
        return _page(body, active_tab="leaderboard")

    @app.get("/run-search", include_in_schema=False, response_model=None)
    def run_search_get() -> RedirectResponse:
        """POST-only form target; refresh/back must not return JSON 405."""
        return RedirectResponse("/", status_code=303)

    @app.get("/run-search/results", response_class=HTMLResponse, include_in_schema=False)
    def run_search_results(run_id: str = "") -> HTMLResponse:
        if not _SCOUT_RUN_ID.match(run_id):
            return _page(
                '<div class="card error"><p>Invalid run id.</p><p><a href="/">← Back</a></p></div>'
            )
        report = svc.run(run_id)
        if report is None:
            return _page(
                '<div class="card error"><p>Run not found (it may have expired on this server).</p>'
                '<p><a href="/">← Back</a></p></div>'
            )
        return _page(_render_results_body(report, niche_names), active_tab="search")

    @app.get("/run-search/results.csv", include_in_schema=False)
    def run_search_results_csv(run_id: str = "") -> Response:
        if not _SCOUT_RUN_ID.match(run_id):
            return Response(status_code=400, content="Invalid run id")
        report = svc.run(run_id)
        if report is None:
            return Response(status_code=404, content="Run not found on this server instance")
        body = export_results_csv_bytes(report.results)
        filename = f"scout-{run_id}.csv"
        return Response(
            content=body,
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "cache-control": "private, no-store",
            },
        )

    def _rows_to_scored(rows: list[dict[str, Any]]) -> list[ScoredCommunity]:
        out: list[ScoredCommunity] = []
        for row in rows:
            payload = {k: v for k, v in row.items() if k != "best_score"}
            out.append(ScoredCommunity.model_validate(payload))
        return out

    @app.get("/dashboard/leaderboard.csv", include_in_schema=False)
    def dashboard_leaderboard_csv(
        niche: str = "",
        min_score: float = Query(35.0, ge=0, le=100),
        limit: int = Query(200, ge=1, le=200),
    ) -> Response:
        rows = svc.leaderboard(niche=niche or None, min_score=min_score, limit=limit)
        body = export_results_csv_bytes(_rows_to_scored(rows))
        return Response(
            content=body,
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": 'attachment; filename="scout-leaderboard.csv"',
                "cache-control": "private, no-store",
            },
        )

    @app.post("/run-search", include_in_schema=False, response_model=None)
    async def run_search(
        audience: str = Form(""),
        provider: str = Form("fake"),
        niche: str = Form(""),
        extra_terms: str = Form(""),
        max_spend: float = Form(5.0),
        dry_run: str | None = Form(None),
    ) -> HTMLResponse | RedirectResponse:
        if audience and audience not in audiences:
            return _page(
                '<div class="card error"><p>Unknown audience.</p>'
                '<p><a href="/">← Back</a></p></div>'
            )
        if provider not in _ALLOWED_PROVIDERS:
            return _page(
                '<div class="card error"><p>Unknown provider.</p>'
                '<p><a href="/">← Back</a></p></div>'
            )
        parsed_extra = _parse_extra_terms(extra_terms)
        req = _search_request_from_form(
            audience=audience,
            provider=provider,
            niche=niche,
            extra_terms=parsed_extra,
            max_spend=max_spend,
            dry_run=dry_run == "1",
        )
        try:
            if (
                provider == "apify"
                and is_grok_hosted()
                and not req.dry_run
                and not req.niches
                and not req.extra_terms
            ):
                return _page(
                    '<div class="card error"><p>No Apify hospedado, escolha um nicho '
                    "da lista ou preencha <b>Seus termos de busca</b>. "
                    "Só &quot;Todos os nichos&quot; sem termos extras é a busca ampla "
                    "(mais lenta).</p>"
                    '<p><a href="/">← Voltar</a></p></div>'
                )
            if provider == "apify" and is_grok_hosted() and not req.dry_run and niche == "__all__":
                return _page(
                    '<div class="card error"><p>Busca ampla (todos os nichos) desativada '
                    "no Apify hospedado. Use um nicho ou seus termos.</p>"
                    '<p><a href="/">← Voltar</a></p></div>'
                )
            if req.dry_run:
                est = await asyncio.to_thread(svc.estimate, req)
                est_html = (
                    "<ul>"
                    + "".join(
                        f"<li>{html.escape(line.provider)} ({line.role}): "
                        f"${line.usd_low:.2f}-${line.usd_high:.2f}</li>"
                        for line in est.lines
                    )
                    + "</ul>"
                )
                body = f'<div class="card"><h2>Dry run estimate</h2><p>${est.usd_low:.2f}-'
                body += f"${est.usd_high:.2f} USD</p>{est_html}"
                body += '<p><a href="/">← Back</a></p></div>'
                return _page(body)
            if provider == "apify" and is_grok_hosted():
                started = await asyncio.to_thread(
                    svc.start_apify_hosted_search,
                    req,
                    enforce_daily_budget=True,
                )
                poll_q = _apify_poll_query(
                    run=started.apify_run_id,
                    sid=started.scout_run_id,
                    audience=audience,
                    niche=niche,
                    extra_terms=parsed_extra,
                    max_spend=max_spend,
                )
                return RedirectResponse(f"/run-search/apify?{poll_q}", status_code=303)
            report = await asyncio.to_thread(
                svc.search,
                req,
                enforce_daily_budget=True,
            )
            return RedirectResponse(
                f"/run-search/results?run_id={quote(report.run_id)}",
                status_code=303,
            )
        except (
            BudgetExceededError,
            DailyRunLimitExceededError,
            ProviderError,
            ValueError,
        ) as exc:
            return _page(
                f'<div class="card error"><p>{html.escape(str(exc))}</p>'
                f'<p><a href="/">← Back</a></p></div>'
            )
        except Exception:
            logger.exception("hosted run-search failed")
            return _page(
                '<div class="card error"><p>Search failed on the server. '
                "Try <b>fake</b> provider first, or dry run.</p>"
                '<p><a href="/">← Back</a></p></div>'
            )

    @app.get("/run-search/apify", include_in_schema=False, response_model=None)
    async def apify_poll(
        run: str,
        sid: str,
        audience: str = "",
        niche: str = "",
        extra: str = "",
        max_spend: float = 5.0,
        provider: str = "apify",
    ) -> HTMLResponse | RedirectResponse:
        if not _APIFY_RUN_ID.match(run) or not _SCOUT_RUN_ID.match(sid):
            return _page(
                '<div class="card error"><p>Invalid Apify poll link.</p>'
                '<p><a href="/">← Back</a></p></div>'
            )
        if audience and audience not in audiences:
            return _page(
                '<div class="card error"><p>Unknown audience.</p>'
                '<p><a href="/">← Back</a></p></div>'
            )
        if provider != "apify":
            return _page(
                '<div class="card error"><p>Invalid Apify poll request.</p>'
                '<p><a href="/">← Back</a></p></div>'
            )
        poll_extra = _extra_terms_from_query(extra)
        req = _search_request_from_form(
            audience=audience,
            provider=provider,
            niche=niche,
            extra_terms=poll_extra,
            max_spend=max_spend,
            dry_run=False,
        )
        try:
            status, report = await asyncio.to_thread(
                svc.poll_apify_hosted_search,
                run,
                req,
                scout_run_id=sid,
                wait_seconds=0,
            )
            if report is None:
                poll_q = _apify_poll_query(
                    run=run,
                    sid=sid,
                    audience=audience,
                    niche=niche,
                    extra_terms=poll_extra,
                    max_spend=max_spend,
                )
                poll_path = f"/run-search/apify?{poll_q}"
                body = _apify_waiting_html(
                    status=status,
                    sid=sid,
                    run=run,
                    poll_path=poll_path,
                    niche_label=_niche_label_from_form(niche, poll_extra),
                )
                return _page(
                    body,
                    refresh_seconds=_APIFY_POLL_REFRESH_SECONDS,
                    title="Apify search",
                    active_tab="search",
                )
            return RedirectResponse(
                f"/run-search/results?run_id={quote(report.run_id)}",
                status_code=303,
            )
        except (
            BudgetExceededError,
            DailyRunLimitExceededError,
            ProviderError,
            ValueError,
        ) as exc:
            return _page(
                f'<div class="card error"><p>{html.escape(str(exc))}</p>'
                f'<p><a href="/">← Back</a></p></div>'
            )
        except Exception:
            logger.exception("hosted apify poll failed")
            return _page(
                '<div class="card error"><p>Could not load Apify results. '
                "Check APIFY_TOKEN and try again.</p>"
                '<p><a href="/">← Back</a></p></div>'
            )
