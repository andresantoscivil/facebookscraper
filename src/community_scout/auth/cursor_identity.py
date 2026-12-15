"""Verify Cursor app identity JWTs on incoming HTTP requests (private/team apps)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx
import jwt
from jwt import PyJWKClient
from starlette.requests import Request

HEADER_V2 = "x-cursor-identity-v2"
HEADER_PERSON = "x-cursor-identity"
DEFAULT_ISSUER = "https://api.cursor.com/apps/identity"
DEV_ISSUER = "cursor:dev"
IDENTITY_VERSION = 2
CLOCK_TOLERANCE_SECONDS = 60
_JWKS_CLIENTS: dict[str, PyJWKClient] = {}


@dataclass(frozen=True, slots=True)
class Identity:
    verified: bool
    reason: str = ""
    sub: str = ""
    email: str = ""
    name: str = ""
    app_visibility: Literal["private", "team", "public"] = "private"
    kind: Literal["person", "key"] = "person"
    simulated: bool = False
    claims: dict[str, Any] = field(default_factory=dict)


def _trim(value: str | None) -> str:
    return value.strip() if isinstance(value, str) else ""


def _app_id() -> str:
    return _trim(os.environ.get("CURSOR_APP_ID"))


def _issuer() -> str:
    return (_trim(os.environ.get("CURSOR_APP_IDENTITY_ISSUER")) or DEFAULT_ISSUER).rstrip("/")


def _jwks_client(issuer: str) -> PyJWKClient:
    if issuer not in _JWKS_CLIENTS:
        _JWKS_CLIENTS[issuer] = PyJWKClient(f"{issuer}/keys", cache_keys=True)
    return _JWKS_CLIENTS[issuer]


def _dev_viewer() -> Identity:
    if _app_id() or _trim(os.environ.get("VERCEL")):
        return Identity(verified=False, reason="missing_header")
    return Identity(
        verified=True,
        sub="user:dev",
        email="dev@example.com",
        name="Dev Viewer",
        app_visibility="team",
        kind="person",
        simulated=True,
        claims={"app_visibility": "team", "kind": "person", "ver": IDENTITY_VERSION},
    )


def _verify_token(token: str, *, source: Literal["v2", "person", "forwarded"]) -> Identity:
    app_id = _app_id()
    if not app_id:
        return Identity(verified=False, reason="app_id_unset")
    if not token:
        return Identity(verified=False, reason="malformed_token")

    issuer = _issuer()

    def _audience_ok(aud_claim: object) -> bool:
        if aud_claim == app_id:
            return True
        if isinstance(aud_claim, list):
            return app_id in aud_claim
        return False

    try:
        signing_key = _jwks_client(issuer).get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            issuer=issuer,
            leeway=CLOCK_TOLERANCE_SECONDS,
            options={"verify_aud": False, "require": ["exp", "sub"]},
        )
    except jwt.ExpiredSignatureError:
        return Identity(verified=False, reason="expired")
    except jwt.InvalidIssuerError:
        return Identity(verified=False, reason="wrong_issuer")
    except jwt.PyJWTError:
        return Identity(verified=False, reason="bad_signature")
    except httpx.HTTPError:
        return Identity(verified=False, reason="issuer_unreachable")
    except Exception:
        return Identity(verified=False, reason="malformed_token")

    if not _audience_ok(claims.get("aud")):
        return Identity(verified=False, reason="wrong_audience")

    if source == "v2":
        kind = claims.get("kind")
        ver = claims.get("ver")
        if kind not in ("person", "key") or ver != IDENTITY_VERSION:
            return Identity(verified=False, reason="invalid_claims")
    elif source == "person":
        claims = {**claims, "kind": "person", "ver": IDENTITY_VERSION}

    visibility = claims.get("app_visibility", "private")
    if visibility not in ("private", "team", "public"):
        visibility = "private"

    kind = claims.get("kind", "person")
    if kind not in ("person", "key"):
        return Identity(verified=False, reason="invalid_claims")

    sub = str(claims.get("sub", ""))
    if not sub:
        return Identity(verified=False, reason="invalid_claims")

    return Identity(
        verified=True,
        sub=sub,
        email=str(claims.get("email", "")),
        name=str(claims.get("name", "")),
        app_visibility=visibility,  # type: ignore[arg-type]
        kind=kind,  # type: ignore[arg-type]
        claims=dict(claims),
    )


async def get_identity(request: Request) -> Identity:
    token_v2 = request.headers.get(HEADER_V2)
    if token_v2:
        return _verify_token(token_v2, source="v2")
    person = request.headers.get(HEADER_PERSON)
    if person:
        return _verify_token(person, source="person")
    return _dev_viewer()


async def require_identity(request: Request) -> Identity:
    identity = await get_identity(request)
    if identity.verified:
        return identity
    raise IdentityError(identity.reason)


class IdentityError(Exception):
    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)
