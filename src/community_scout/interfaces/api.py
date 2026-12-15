from __future__ import annotations

from functools import lru_cache
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from community_scout import __version__
from community_scout.auth.cursor_identity import IdentityError, require_identity
from community_scout.cost import DEFAULT_KEEP_RATIO, BudgetExceededError, DailyRunLimitExceededError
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

api = APIRouter(dependencies=[Depends(require_identity)])


async def _identity_http_exception_handler(_: Request, exc: IdentityError) -> JSONResponse:
    return JSONResponse(
        {"error": "unauthorized", "reason": exc.reason},
        status_code=401,
        headers={"cache-control": "private, no-store"},
    )


app.add_exception_handler(IdentityError, _identity_http_exception_handler)  # type: ignore[arg-type]


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@api.get("/providers")
def providers(service: ScoutService = Depends(get_service)) -> list[dict[str, Any]]:
    return service.providers()


@api.get("/audiences")
def audiences(service: ScoutService = Depends(get_service)) -> list[str]:
    return service.audiences()


@api.post("/estimate")
def estimate(
    request: SearchRequest, service: ScoutService = Depends(get_service)
) -> dict[str, Any]:
    try:
        return service.estimate(request).summary()
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@api.post("/cost-projection")
def cost_projection(
    request: ProjectionRequest, service: ScoutService = Depends(get_service)
) -> dict[str, Any]:
    try:
        return service.project(
            request.communities, request.provider, request.enricher, request.keep_ratio
        ).summary()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@api.post("/search")
def search(request: SearchRequest, service: ScoutService = Depends(get_service)) -> dict[str, Any]:
    sanitized = request.model_copy(update={"export_path": None, "force": False})
    try:
        report = service.search(
            sanitized,
            allow_force=False,
            confine_exports=True,
            enforce_daily_budget=True,
        )
    except BudgetExceededError as exc:
        raise HTTPException(
            status_code=402, detail={"error": str(exc), "estimate": exc.estimate.summary()}
        ) from exc
    except DailyRunLimitExceededError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except ProviderError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return report.model_dump(mode="json")


@api.get("/runs")
def runs(
    limit: int = Query(20, ge=1, le=500), service: ScoutService = Depends(get_service)
) -> list[dict[str, Any]]:
    return service.runs(limit)


@api.get("/runs/{run_id}")
def run(run_id: str, service: ScoutService = Depends(get_service)) -> dict[str, Any]:
    report = service.run(run_id)
    if report is None:
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found")
    return report.model_dump(mode="json")


@api.get("/communities")
def communities(
    limit: int = Query(50, ge=1, le=1000),
    min_score: float = Query(0.0, ge=0, le=100),
    service: ScoutService = Depends(get_service),
) -> list[dict[str, Any]]:
    return service.top_communities(limit, min_score)


app.include_router(api)
