"""Server-rendered dashboard for serverless hosting (no NiceGUI / WebSockets)."""

from __future__ import annotations

import asyncio
import html
import logging
import re
from functools import lru_cache
from urllib.parse import quote, urlencode

from fastapi import FastAPI, Form
from fastapi.responses import HTMLResponse, RedirectResponse

from community_scout.cost import (
    BudgetExceededError,
    DailyRunLimitExceededError,
)
from community_scout.hosting import is_grok_hosted
from community_scout.models import RunReport
from community_scout.providers.base import ProviderError
from community_scout.service import ScoutService, SearchRequest

logger = logging.getLogger(__name__)

_ALLOWED_PROVIDERS = frozenset({"fake", "apify", "serpapi", "brave"})
_HOSTED_APIFY_MAX_ITEMS = 40
_HOSTED_APIFY_MAX_QUERIES = 10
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
  const msgs={
    fake:"Modo fake: dados de amostra, sem cobrança Apify.",
    apify:"Modo Apify ativo: próxima busca usa grupos reais do Facebook (pode levar minutos).",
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
    form.addEventListener("submit",function(){
      if(sel&&sel.value==="apify"&&dry&&!dry.checked){overlay.hidden=false;}
    });
  }
})();
"""


@lru_cache(maxsize=1)
def _service() -> ScoutService:
    return ScoutService()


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


def _render_results_body(report: RunReport) -> str:
    row_parts: list[str] = []
    for item in report.results[:50]:
        link = _group_link_html(
            item.community.url,
            name=item.community.name,
            group_key=item.community.key,
            provider=report.provider,
        )
        row_parts.append(
            f"<tr><td>{item.rank}</td><td>{item.score.total:.1f}</td>"
            f"<td>{html.escape(item.community.name)}</td>"
            f"<td>{item.community.member_count or '?'}</td>"
            f"<td>{link}</td></tr>"
        )
    rows = "".join(row_parts)
    sample_names = any(item.community.key.startswith("sample-") for item in report.results[:5])
    return f"""<div class="card"><h2>Results</h2>
{_run_meta(report)}
{_results_intro(report.provider, sample_names=sample_names)}
<p>Run <code>{html.escape(report.run_id)}</code></p>
<table><thead><tr><th>#</th><th>Score</th><th>Group</th><th>Members</th><th>Link</th></tr></thead>
<tbody>{rows}</tbody></table>
<p><a href="/">← New search</a></p></div>"""


def _search_request_from_form(
    *,
    audience: str,
    provider: str,
    niche: str,
    max_spend: float,
    dry_run: bool,
) -> SearchRequest:
    hosted_apify = provider == "apify" and is_grok_hosted()
    return SearchRequest(
        audience=audience or None,
        provider=provider,
        niches=[niche] if niche else None,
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
    max_spend: float,
) -> str:
    return urlencode(
        {
            "run": run,
            "sid": sid,
            "audience": audience,
            "niche": niche,
            "max_spend": max_spend,
            "provider": "apify",
        }
    )


def _apify_waiting_html(
    *,
    status: str,
    sid: str,
    run: str,
    poll_path: str,
) -> str:
    return f"""<div class="card progress-card" style="max-width:none;margin:1rem auto">
{_SPINNER_BLOCK}
<p class="muted">Apify status: <b>{html.escape(status)}</b></p>
<p class="muted">Atualizando a cada {_APIFY_POLL_REFRESH_SECONDS}s. Buscas completas costumam
levar 1-5 minutos.</p>
<p class="meta">Scout <code>{html.escape(sid)}</code> · Apify <code>{html.escape(run)}</code></p>
<p><a href="{html.escape(poll_path)}">Atualizar agora</a> · <a href="/">Cancelar</a></p></div>"""


def _page(
    body: str,
    *,
    title: str = "Facebook Community Scout",
    refresh_seconds: int | None = None,
    extra_script: str | None = None,
) -> HTMLResponse:
    refresh_meta = ""
    if refresh_seconds:
        refresh_meta = f'<meta http-equiv="refresh" content="{refresh_seconds}"/>'
    script_block = f"<script>{extra_script}</script>" if extra_script else ""
    doc = f"""<!DOCTYPE html>
<html lang="pt-BR"><head><meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
{refresh_meta}
<title>{html.escape(title)}</title>
<style>{_STYLE}</style></head><body><main>
<h1>Facebook Community Scout</h1>
{body}
</main>{script_block}</body></html>"""
    return HTMLResponse(doc, headers={"cache-control": "private, no-store"})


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
        body = f"""
<div class="card">
<p class="ok">Signed in via Grok Build.</p>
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
<label>Niche (optional)</label>
<select name="niche">
<option value="">All niches</option>
{"".join(f'<option value="{html.escape(n)}">{html.escape(n)}</option>' for n in niche_names)}
</select>
<label>Max spend (USD)</label>
<input type="number" name="max_spend" step="0.5" min="0"
 value="{svc.settings.app.budget.max_spend_usd}"/>
<label><input type="checkbox" name="dry_run" value="1" id="dry-run"/>
 Dry run only (estimate, no API calls)</label>
<button type="submit" id="run-submit">Run search</button>
</form>
</div>"""
        return _page(body, extra_script=_HOSTED_FORM_SCRIPT)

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
        return _page(_render_results_body(report))

    @app.post("/run-search", include_in_schema=False, response_model=None)
    async def run_search(
        audience: str = Form(""),
        provider: str = Form("fake"),
        niche: str = Form(""),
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
        req = _search_request_from_form(
            audience=audience,
            provider=provider,
            niche=niche,
            max_spend=max_spend,
            dry_run=dry_run == "1",
        )
        try:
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
        req = _search_request_from_form(
            audience=audience,
            provider=provider,
            niche=niche,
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
                    max_spend=max_spend,
                )
                poll_path = f"/run-search/apify?{poll_q}"
                body = _apify_waiting_html(
                    status=status,
                    sid=sid,
                    run=run,
                    poll_path=poll_path,
                )
                return _page(
                    body,
                    refresh_seconds=_APIFY_POLL_REFRESH_SECONDS,
                    title="Apify search",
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
