"""HTTP middleware that requires a verified Cursor viewer identity."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from community_scout.auth.cursor_identity import get_identity

PUBLIC_PATHS = {"/health"}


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
        if request.url.path in PUBLIC_PATHS:
            return await call_next(request)

        identity = await get_identity(request)
        if not identity.verified:
            return JSONResponse(
                {"error": "unauthorized", "reason": identity.reason},
                status_code=401,
                headers={"cache-control": "private, no-store"},
            )
        request.state.cursor_identity = identity
        response = await call_next(request)
        response.headers.setdefault("cache-control", "private, no-store")
        return response
