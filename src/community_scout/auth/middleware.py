"""HTTP middleware that requires a verified Cursor viewer identity."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response

from community_scout.auth.cursor_identity import get_identity

PUBLIC_PATHS = {"/health"}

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
    if path in _API_PATHS:
        return True
    return path.startswith("/runs/")


_SIGN_IN_HTML = """<!DOCTYPE html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>Facebook Community Scout</title>
    <style>
      body { font-family: system-ui, sans-serif; background: #0f1419; color: #e2e8f0;
             display: flex; min-height: 100vh; align-items: center; justify-content: center;
             margin: 0; padding: 1.5rem; }
      main { max-width: 28rem; text-align: center; }
      h1 { font-size: 1.5rem; margin-bottom: 0.75rem; }
      p { color: #94a3b8; line-height: 1.5; }
    </style>
  </head>
  <body>
    <main>
      <h1>Facebook Community Scout</h1>
      <p>Sign in to Grok Build with an account that can open this app, then open it from
         your Apps dashboard or the agent chat.</p>
    </main>
  </body>
</html>
"""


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
                    _SIGN_IN_HTML,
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
