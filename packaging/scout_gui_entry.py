"""PyInstaller entry point for the desktop app."""

from __future__ import annotations

import os
import sys
from pathlib import Path

if getattr(sys, "frozen", False):
    base = Path(sys.executable).resolve().parent
    os.environ.setdefault("SCOUT_HOME", str(base))

from community_scout.interfaces.gui import main

if __name__ == "__main__":
    main()