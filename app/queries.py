"""Analytical queries over the OBT Parquet snapshot, executed by an embedded DuckDB.

Every query reads the same file (the One Big Table) through `read_parquet($path)`.
All values, including the file path and user filters, are bound as named parameters
($name); no SQL is ever built from user input.
"""

from datetime import datetime
from pathlib import Path
from typing import Any

import duckdb

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PARQUET_PATH = PROJECT_ROOT / "data" / "garage_stats_obt.parquet"

Row = dict[str, Any]


class DatasetNotFoundError(FileNotFoundError):
    """Raised when the OBT Parquet file has not been generated yet."""


def dataset_exists(parquet_path: Path = PARQUET_PATH) -> bool:
    """Return True if the OBT Parquet file exists."""
    return parquet_path.is_file()


def _fetch_all(sql: str, params: dict[str, Any], parquet_path: Path) -> list[Row]:
    """Run a parameterized query against the Parquet file and return rows as dicts."""
    if not dataset_exists(parquet_path):
        raise DatasetNotFoundError(f"{parquet_path.name} not found. Run `python -m job.build_obt` first.")
    with duckdb.connect() as con:
        cursor = con.execute(sql, {"path": parquet_path.as_posix(), **params})
        columns = [col[0] for col in cursor.description]
        return [dict(zip(columns, row)) for row in cursor.fetchall()]


def get_updated_at(parquet_path: Path = PARQUET_PATH) -> datetime | None:
    """Return the snapshot's updated_at (UTC), or None if the dataset does not exist."""
    if not dataset_exists(parquet_path):
        return None
    rows = _fetch_all("SELECT MAX(updated_at) AS updated_at FROM read_parquet($path)", {}, parquet_path)
    return rows[0]["updated_at"]


def get_makes(limit: int, parquet_path: Path = PARQUET_PATH) -> list[Row]:
    """Most serviced makes: occurrences summed over all models and categories.

    avg_ticket_amount is weighted by total_occurrences of each OBT row.
    """
    sql = """
        SELECT
            make,
            SUM(total_occurrences) AS total_occurrences,
            ROUND(SUM(avg_ticket_amount * total_occurrences) / SUM(total_occurrences), 2) AS avg_ticket_amount
        FROM read_parquet($path)
        GROUP BY make
        ORDER BY total_occurrences DESC, make
        LIMIT $limit
    """
    return _fetch_all(sql, {"limit": limit}, parquet_path)


def get_models(
    make: str | None,
    issue_category: str | None,
    limit: int,
    parquet_path: Path = PARQUET_PATH,
) -> list[Row]:
    """Volume and weighted average ticket per (make, model).

    Optional filters are case-insensitive; a None filter matches everything.
    """
    sql = """
        SELECT
            make,
            model,
            SUM(total_occurrences) AS total_occurrences,
            ROUND(SUM(avg_ticket_amount * total_occurrences) / SUM(total_occurrences), 2) AS avg_ticket_amount
        FROM read_parquet($path)
        WHERE ($make IS NULL OR lower(make) = lower($make))
          AND ($issue_category IS NULL OR lower(issue_category) = lower($issue_category))
        GROUP BY make, model
        ORDER BY total_occurrences DESC, make, model
        LIMIT $limit
    """
    params = {"make": make, "issue_category": issue_category, "limit": limit}
    return _fetch_all(sql, params, parquet_path)


def get_recurrences(
    make: str | None,
    issue_category: str | None,
    min_occurrences: int,
    limit: int,
    parquet_path: Path = PARQUET_PATH,
) -> list[Row]:
    """OBT rows where problems come back most, sorted by recurrence_rate_pct.

    min_occurrences keeps tiny groups from topping the list with 100% rates.
    """
    sql = """
        SELECT
            make,
            model,
            issue_category,
            total_occurrences,
            distinct_vehicles,
            recurrence_rate_pct
        FROM read_parquet($path)
        WHERE total_occurrences >= $min_occurrences
          AND ($make IS NULL OR lower(make) = lower($make))
          AND ($issue_category IS NULL OR lower(issue_category) = lower($issue_category))
        ORDER BY recurrence_rate_pct DESC, total_occurrences DESC, make, model, issue_category
        LIMIT $limit
    """
    params = {
        "make": make,
        "issue_category": issue_category,
        "min_occurrences": min_occurrences,
        "limit": limit,
    }
    return _fetch_all(sql, params, parquet_path)
