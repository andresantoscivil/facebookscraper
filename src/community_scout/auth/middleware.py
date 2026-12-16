"""HTTP middleware that requires a verified Cursor viewer identity."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response

from community_scout.auth.cursor_identity import get_identity
from community_scout.auth.sign_in_page import sign_in_html

PUBLIC_PATHS = {"/health", "/ready"}

_HOSTED_UI_PATHS = frozenset({"/", "/run-search"})

# REST JSON routes (NiceGUI dashboard calls ScoutService in-process, not these paths).
_API_PATHS = frozenset(
    {
        "/providers",
        "/audiences",
        "/estimate",
        "/cost-projection",
        "/search",
        "/runs",
        "/communities",
    }
)


def _requires_identity(path: str) -> bool:
    if path in PUBLIC_PATHS:
        return False
    if path in _HOSTED_UI_PATHS or path.startswith(("/run-search/", "/dashboard")):
        return True
    if path in _API_PATHS:
        return True
    return path.startswith("/runs/")


def _wants_json(request: Request) -> bool:
    accept = request.headers.get("accept", "")
    return "application/json" in accept and "text/html" not in accept


def install_identity_middleware(app: object) -> None:
    from fastapi import FastAPI

    if not isinstance(app, FastAPI):
        msg = "install_identity_middleware expects a FastAPI application"
        raise TypeError(msg)

    @app.middleware("http")
    async def cursor_identity_gate(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        path = request.url.path
        identity = await get_identity(request)
        if identity.verified:
            request.state.cursor_identity = identity
        elif _requires_identity(path):
            if request.method in ("GET", "HEAD") and not _wants_json(request):
                return HTMLResponse(
                    sign_in_html(),
                    status_code=200,
                    headers={"cache-control": "private, no-store"},
                )
            return JSONResponse(
                {"error": "unauthorized", "reason": identity.reason},
                status_code=401,
                headers={"cache-control": "private, no-store"},
            )
        response = await call_next(request)
        response.headers.setdefault("cache-control", "private, no-store")
        return response
