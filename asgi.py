"""ASGI entry at repo root for Vercel (module file must exist for entrypoint discovery)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

_ROOT = Path(__file__).resolve().parent
os.environ.setdefault("SCOUT_HOME", str(_ROOT))

if TYPE_CHECKING:
    from fastapi import FastAPI


def _load_app() -> FastAPI:
    from community_scout.interfaces.web import app as loaded

    return loaded


app = _load_app()