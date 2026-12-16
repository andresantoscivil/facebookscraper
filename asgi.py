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
if os.environ.get("VERCEL") or os.environ.get("CURSOR_APP_ID"):
    os.environ.setdefault("VERCEL", "1")
    os.environ.setdefault("SCOUT_DB_PATH", "/tmp/scout.db")

if TYPE_CHECKING:
    from fastapi import FastAPI

def _minimal_app() -> FastAPI:
    from fastapi import FastAPI
    from starlette.responses import HTMLResponse

    from community_scout.auth.sign_in_page import sign_in_html

    mini = FastAPI(title="Facebook Community Scout")

    @mini.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @mini.get("/")
    def sign_in() -> HTMLResponse:
        return HTMLResponse(
            sign_in_html(),
            status_code=200,
            headers={"cache-control": "private, no-store"},
        )

    return mini


def _load_app() -> FastAPI:
    try:
        from community_scout.interfaces.web import app as loaded

        return loaded
    except Exception:
        import sys
        import traceback

        traceback.print_exc(file=sys.stderr)
        from community_scout.auth.middleware import install_identity_middleware
        from community_scout.interfaces.api import app as api_app
        from community_scout.interfaces.hosted_ui import mount_hosted_ui

        install_identity_middleware(api_app)
        mount_hosted_ui(api_app)
        return api_app


try:
    app = _load_app()
except Exception:
    import sys
    import traceback

    traceback.print_exc(file=sys.stderr)
    app = _minimal_app()