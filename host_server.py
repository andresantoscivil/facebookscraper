"""Hosted web entrypoint for the Community Scout dashboard (Grok Build / publish-app)."""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.environ.setdefault("SCOUT_HOME", str(ROOT))

from community_scout.interfaces.gui import run_gui  # noqa: E402

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    run_gui(
        native=False,
        hosted=True,
        host="0.0.0.0",
        port=port,
    )