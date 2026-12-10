"""Pydantic response models for the public API."""

from datetime import datetime
from typing import Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class HealthResponse(BaseModel):
    """Liveness plus dataset availability."""

    status: str = Field(examples=["ok"])
    dataset_available: bool
    updated_at: datetime | None = Field(description="Snapshot time (UTC), or null if there is no dataset yet.")


class StatsResponse(BaseModel, Generic[T]):
    """Envelope shared by every /stats/* endpoint."""

    updated_at: datetime = Field(description="When the daily batch job built the snapshot (UTC).")
    count: int = Field(description="Number of items in `data`.")
    data: list[T]


class MakeStat(BaseModel):
    """Aggregated statistics for one vehicle make."""

    make: str
    total_occurrences: int
    avg_ticket_amount: float = Field(description="EUR, weighted by occurrences.")


class ModelStat(BaseModel):
    """Aggregated statistics for one (make, model)."""

    make: str
    model: str
    total_occurrences: int
    avg_ticket_amount: float = Field(description="EUR, weighted by occurrences.")


class RecurrenceStat(BaseModel):
    """Recurrence statistics for one (make, model, issue_category) group."""

    make: str
    model: str
    issue_category: str
    total_occurrences: int
    distinct_vehicles: int
    recurrence_rate_pct: float = Field(
        description="% of distinct vehicles with 2+ completed orders of this category within 90 days."
    )
