"""ASGI entry: REST API plus NiceGUI dashboard (Vercel / Grok Build hosting)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from community_scout.hosting import is_grok_hosted

# SCOUT_HOME is set by asgi.py at the deploy root; do not override from the package path.

if TYPE_CHECKING:
    from fastapi import FastAPI


def _create_app() -> FastAPI:
    from community_scout.auth.middleware import install_identity_middleware
    from community_scout.interfaces.api import app as api_app

    install_identity_middleware(api_app)
    if is_grok_hosted():
        from community_scout.interfaces.hosted_ui import mount_hosted_ui

        mount_hosted_ui(api_app)
        return api_app
    try:
        from community_scout.interfaces.gui import mount_dashboard_on

        mount_dashboard_on(api_app, hosted=True)
    except ImportError:
        from community_scout.interfaces.hosted_ui import mount_hosted_ui

        mount_hosted_ui(api_app)
    return api_app


app = _create_app()
