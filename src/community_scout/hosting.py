"""Detect Cursor / Grok Build hosted runtime."""

from __future__ import annotations

import os


def is_grok_hosted() -> bool:
    """True on serverless Grok Build hosting (not local `scout ui`)."""
    return bool(os.environ.get("VERCEL") or os.environ.get("CURSOR_APP_ID"))
