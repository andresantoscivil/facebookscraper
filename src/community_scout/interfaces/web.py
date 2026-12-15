"""ASGI entry: REST API plus NiceGUI dashboard (Vercel / Grok Build hosting)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

_ROOT = Path(__file__).resolve().parents[3]
os.environ.setdefault("SCOUT_HOME", str(_ROOT))

if TYPE_CHECKING:
    from fastapi import FastAPI


def _create_app() -> FastAPI:
    from community_scout.auth.middleware import install_identity_middleware
    from community_scout.interfaces.api import app as api_app
    from community_scout.interfaces.gui import mount_dashboard_on

    install_identity_middleware(api_app)
    mount_dashboard_on(api_app, hosted=True)
    return api_app


app = _create_app()
