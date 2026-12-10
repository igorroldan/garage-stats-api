"""Privacy guarantees of the OBT Parquet produced by job/build_obt.py.

These tests fail if any PII column or individual id reaches the Parquet, if any PII
value leaks into it, or if any group is below K_ANONYMITY_MIN.
"""

import sqlite3
from pathlib import Path

import duckdb
import pytest

from job.build_obt import K_ANONYMITY_MIN

PII_COLUMNS = {"full_name", "phone", "email", "license_plate", "business_name"}
EXPECTED_COLUMNS = {
    "make",
    "model",
    "issue_category",
    "total_occurrences",
    "distinct_vehicles",
    "avg_ticket_amount",
    "recurrence_rate_pct",
    "updated_at",
}


def parquet_columns(parquet_path: Path) -> set[str]:
    """Column names of the Parquet file."""
    rows = duckdb.execute("DESCRIBE SELECT * FROM read_parquet(?)", [parquet_path.as_posix()]).fetchall()
    return {row[0] for row in rows}


@pytest.fixture(scope="module")
def db_path(built_paths: tuple[Path, Path]) -> Path:
    return built_paths[0]


@pytest.fixture(scope="module")
def parquet_path(built_paths: tuple[Path, Path]) -> Path:
    return built_paths[1]


def test_no_pii_columns(parquet_path: Path) -> None:
    assert parquet_columns(parquet_path).isdisjoint(PII_COLUMNS)


def test_no_individual_id_columns(parquet_path: Path) -> None:
    columns = parquet_columns(parquet_path)
    assert not [c for c in columns if c == "id" or c.endswith("_id")]


def test_only_allowlisted_columns(parquet_path: Path) -> None:
    """Any new column must be reviewed for privacy before it is added here."""
    assert parquet_columns(parquet_path) == EXPECTED_COLUMNS


def test_every_group_meets_k_anonymity(parquet_path: Path) -> None:
    smallest = duckdb.execute(
        "SELECT MIN(total_occurrences) FROM read_parquet(?)", [parquet_path.as_posix()]
    ).fetchone()[0]
    assert smallest >= K_ANONYMITY_MIN


def test_small_groups_exist_in_source_and_are_suppressed(db_path: Path, parquet_path: Path) -> None:
    """The seed has groups below the threshold on purpose; none of them may reach the Parquet."""
    with sqlite3.connect(db_path) as conn:
        small_groups = set(
            conn.execute(
                """
                SELECT v.make, v.model, s.issue_category
                FROM service_orders s JOIN vehicles v ON v.id = s.vehicle_id
                WHERE s.status = 'completed'
                GROUP BY 1, 2, 3
                HAVING COUNT(*) < ?
                """,
                [K_ANONYMITY_MIN],
            ).fetchall()
        )
    published = set(
        duckdb.execute(
            "SELECT make, model, issue_category FROM read_parquet(?)", [parquet_path.as_posix()]
        ).fetchall()
    )
    assert small_groups, "seed should create groups below K_ANONYMITY_MIN"
    assert small_groups.isdisjoint(published)


def test_no_pii_values_leak(db_path: Path, parquet_path: Path) -> None:
    """No name, phone, email, plate or garage name appears as a value anywhere in the Parquet."""
    with sqlite3.connect(db_path) as conn:
        pii_values = {
            value
            for (value,) in conn.execute(
                """
                SELECT full_name FROM customers UNION SELECT phone FROM customers
                UNION SELECT email FROM customers UNION SELECT license_plate FROM vehicles
                UNION SELECT business_name FROM garages
                """
            ).fetchall()
        }
    text_values = {
        value
        for row in duckdb.execute(
            "SELECT make, model, issue_category FROM read_parquet(?)", [parquet_path.as_posix()]
        ).fetchall()
        for value in row
    }
    assert text_values.isdisjoint(pii_values)


def test_metric_ranges(parquet_path: Path) -> None:
    rows = duckdb.execute(
        "SELECT distinct_vehicles, total_occurrences, recurrence_rate_pct FROM read_parquet(?)",
        [parquet_path.as_posix()],
    ).fetchall()
    for distinct_vehicles, total_occurrences, recurrence_rate_pct in rows:
        assert 1 <= distinct_vehicles <= total_occurrences
        assert 0 <= recurrence_rate_pct <= 100
