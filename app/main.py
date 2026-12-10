"""Public, read-only API serving anonymized garage statistics from the OBT Parquet snapshot.

Run from the project root:
    python -m uvicorn app.main:app --reload     # docs at http://localhost:8000/docs
"""

from typing import Annotated, Any

from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse

from app import queries
from app.queries import DatasetNotFoundError
from app.schemas import HealthResponse, MakeStat, ModelStat, RecurrenceStat, StatsResponse
from job.build_obt import K_ANONYMITY_MIN

app = FastAPI(
    title="Garage Stats API",
    description=(
        "Public automotive repair statistics from a simulated garage SaaS. "
        "Data is rebuilt daily by a batch job, stripped of personal data and "
        f"aggregated with k-anonymity (groups with fewer than {K_ANONYMITY_MIN} orders are suppressed)."
    ),
    version="1.0.0",
)

# Shared, validated query parameters.
MakeFilter = Annotated[
    str | None,
    Query(min_length=1, max_length=50, description="Filter by make (case-insensitive), e.g. `toyota`."),
]
IssueCategoryFilter = Annotated[
    str | None,
    Query(min_length=1, max_length=50, description="Filter by issue category (case-insensitive), e.g. `brakes`."),
]


@app.exception_handler(DatasetNotFoundError)
def dataset_not_found_handler(request: Request, exc: DatasetNotFoundError) -> JSONResponse:
    """Return 503 while the batch job has not produced the Parquet snapshot yet."""
    return JSONResponse(
        status_code=503,
        content={"detail": "Dataset not available yet: the daily batch job has not generated the snapshot."},
    )


def stats_response(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Wrap query rows in the common /stats/* envelope (updated_at, count, data)."""
    updated_at = queries.get_updated_at()
    if updated_at is None:
        raise DatasetNotFoundError("Dataset disappeared while serving the request.")
    return {"updated_at": updated_at, "count": len(rows), "data": rows}


@app.get("/health", response_model=HealthResponse, tags=["health"])
def health() -> dict[str, Any]:
    """Liveness check. Always 200, even without a dataset, so the container counts as alive."""
    updated_at = queries.get_updated_at()
    return {"status": "ok", "dataset_available": updated_at is not None, "updated_at": updated_at}


@app.get("/stats/makes", response_model=StatsResponse[MakeStat], tags=["stats"])
def stats_makes(
    limit: Annotated[int, Query(ge=1, le=50, description="Max number of makes.")] = 10,
) -> dict[str, Any]:
    """Which makes are serviced the most? Sorted by total_occurrences desc."""
    return stats_response(queries.get_makes(limit))


@app.get("/stats/models", response_model=StatsResponse[ModelStat], tags=["stats"])
def stats_models(
    make: MakeFilter = None,
    issue_category: IssueCategoryFilter = None,
    limit: Annotated[int, Query(ge=1, le=100, description="Max number of models.")] = 20,
) -> dict[str, Any]:
    """Volume and average ticket per model. Sorted by total_occurrences desc."""
    return stats_response(queries.get_models(make, issue_category, limit))


@app.get("/stats/recurrences", response_model=StatsResponse[RecurrenceStat], tags=["stats"])
def stats_recurrences(
    make: MakeFilter = None,
    issue_category: IssueCategoryFilter = None,
    min_occurrences: Annotated[
        int,
        Query(ge=K_ANONYMITY_MIN, description="Only groups with at least this many orders (avoids tiny 100% groups)."),
    ] = 5,
    limit: Annotated[int, Query(ge=1, le=100, description="Max number of groups.")] = 20,
) -> dict[str, Any]:
    """Where do problems come back most? Sorted by recurrence_rate_pct desc."""
    return stats_response(queries.get_recurrences(make, issue_category, min_occurrences, limit))
