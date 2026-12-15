"""ASGI entry at repo root for Vercel (module file must exist for entrypoint discovery)."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

_ROOT = Path(__file__).resolve().parent
_src = _ROOT / "src"
if _src.is_dir():
    sys.path.insert(0, str(_src))

os.environ.setdefault("SCOUT_HOME", str(_ROOT))
if os.environ.get("VERCEL"):
    os.environ.setdefault("SCOUT_DB_PATH", "/tmp/scout.db")

if TYPE_CHECKING:
    from fastapi import FastAPI

_SIGN_IN_HTML = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"/><title>Facebook Community Scout</title>
<style>body{font-family:system-ui;background:#0f1419;color:#e2e8f0;display:flex;min-height:100vh;
align-items:center;justify-content:center;margin:0;padding:1.5rem}main{max-width:28rem;text-align:center}
p{color:#94a3b8;line-height:1.5}</style></head><body><main><h1>Facebook Community Scout</h1>
<p>Sign in to Grok Build with an account that can open this app, then open it from your Apps
dashboard or the agent chat.</p></main></body></html>"""


def _minimal_app() -> FastAPI:
    from fastapi import FastAPI
    from starlette.responses import HTMLResponse

    mini = FastAPI(title="Facebook Community Scout")

    @mini.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @mini.get("/")
    def sign_in() -> HTMLResponse:
        return HTMLResponse(
            _SIGN_IN_HTML,
            status_code=200,
            headers={"cache-control": "private, no-store"},
        )

    return mini


def _load_app() -> FastAPI:
    from community_scout.interfaces.web import app as loaded

    return loaded


try:
    app = _load_app()
except Exception:
    import sys
    import traceback

    traceback.print_exc(file=sys.stderr)
    app = _minimal_app()