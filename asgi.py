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


def _load_app() -> FastAPI:
    from community_scout.interfaces.web import app as loaded

    return loaded


app = _load_app()
