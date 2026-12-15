from __future__ import annotations

from functools import lru_cache
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from community_scout import __version__
from community_scout.cost import DEFAULT_KEEP_RATIO, BudgetExceededError
from community_scout.providers.base import ProviderError
from community_scout.service import ScoutService, SearchRequest


@lru_cache(maxsize=1)
def get_service() -> ScoutService:
    return ScoutService()


class ProjectionRequest(BaseModel):
    communities: int = Field(..., ge=1, description="Ranked groups wanted")
    provider: str | None = None
    enricher: str | None = None
    keep_ratio: float = Field(DEFAULT_KEEP_RATIO, gt=0, le=1)


app = FastAPI(
    title="Facebook Community Scout",
    version=__version__,
    description="Discover and rank public Facebook groups for a target audience.",
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@app.get("/providers")
def providers(service: ScoutService = Depends(get_service)) -> list[dict[str, Any]]:
    return service.providers()


@app.get("/audiences")
def audiences(service: ScoutService = Depends(get_service)) -> list[str]:
    return service.audiences()


@app.post("/estimate")
def estimate(
    request: SearchRequest, service: ScoutService = Depends(get_service)
) -> dict[str, Any]:
    try:
        return service.estimate(request).summary()
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/cost-projection")
def cost_projection(
    request: ProjectionRequest, service: ScoutService = Depends(get_service)
) -> dict[str, Any]:
    try:
        return service.project(
            request.communities, request.provider, request.enricher, request.keep_ratio
        ).summary()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/search")
def search(request: SearchRequest, service: ScoutService = Depends(get_service)) -> dict[str, Any]:
    try:
        report = service.search(request)
    except BudgetExceededError as exc:
        raise HTTPException(
            status_code=402, detail={"error": str(exc), "estimate": exc.estimate.summary()}
        ) from exc
    except ProviderError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return report.model_dump(mode="json")


@app.get("/runs")
def runs(
    limit: int = Query(20, ge=1, le=500), service: ScoutService = Depends(get_service)
) -> list[dict[str, Any]]:
    return service.runs(limit)


@app.get("/runs/{run_id}")
def run(run_id: str, service: ScoutService = Depends(get_service)) -> dict[str, Any]:
    report = service.run(run_id)
    if report is None:
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found")
    return report.model_dump(mode="json")


@app.get("/communities")
def communities(
    limit: int = Query(50, ge=1, le=1000),
    min_score: float = Query(0.0, ge=0, le=100),
    service: ScoutService = Depends(get_service),
) -> list[dict[str, Any]]:
    return service.top_communities(limit, min_score)
