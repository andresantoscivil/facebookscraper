"""Local hosted preview (same ASGI app as Vercel / publish-app)."""

from __future__ import annotations

import os

import uvicorn

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    uvicorn.run(
        "community_scout.interfaces.web:app",
        host="0.0.0.0",
        port=port,
        reload=False,
    )