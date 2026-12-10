"""Daily batch job: SQLite (OLTP) -> anonymized One Big Table in Parquet.

The whole ETL runs as SQL inside DuckDB:
  1. ATTACH the SQLite database read-only (DuckDB `sqlite` extension).
  2. Keep only completed service orders.
  3. Drop every PII column and individual id (vehicle_id is used internally only,
     to compute recurrence, and never reaches the output).
  4. Aggregate to one row per (make, model, issue_category) and suppress groups
     below K_ANONYMITY_MIN.
  5. COPY the result to Parquet, replacing the previous snapshot.

Run from the project root:
    python -m job.build_obt
"""

import os
from datetime import UTC, datetime
from pathlib import Path

import duckdb

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_ROOT / "data" / "garage_saas.db"
PARQUET_PATH = PROJECT_ROOT / "data" / "garage_stats_obt.parquet"

K_ANONYMITY_MIN = 3
RECURRENCE_WINDOW_DAYS = 90

# Parameters, in order: recurrence window (days), updated_at, K_ANONYMITY_MIN.
OBT_SQL = """
WITH completed_orders AS (
    -- Only the columns the OBT needs: no names, phones, emails, plates or garage data.
    SELECT
        v.make,
        v.model,
        s.issue_category,
        s.vehicle_id,  -- internal only, for recurrence; not selected in the output
        s.total_amount,
        CAST(s.created_at AS TIMESTAMP) AS created_at
    FROM oltp.service_orders AS s
    JOIN oltp.vehicles AS v ON v.id = s.vehicle_id
    WHERE s.status = 'completed'
),
order_gaps AS (
    -- Time since the same vehicle's previous completed order of the same category.
    SELECT
        *,
        created_at - LAG(created_at) OVER (
            PARTITION BY vehicle_id, issue_category ORDER BY created_at
        ) AS gap_since_previous
    FROM completed_orders
),
vehicle_recurrence AS (
    -- One flag per (vehicle, category): did it come back within the window?
    SELECT
        vehicle_id,
        issue_category,
        COALESCE(BOOL_OR(gap_since_previous <= to_days(CAST(? AS INTEGER))), FALSE) AS recurred
    FROM order_gaps
    GROUP BY vehicle_id, issue_category
)
SELECT
    o.make,
    o.model,
    o.issue_category,
    COUNT(*) AS total_occurrences,
    COUNT(DISTINCT o.vehicle_id) AS distinct_vehicles,
    ROUND(AVG(o.total_amount), 2) AS avg_ticket_amount,
    ROUND(
        100.0 * COUNT(DISTINCT o.vehicle_id) FILTER (WHERE r.recurred)
        / COUNT(DISTINCT o.vehicle_id),
        1
    ) AS recurrence_rate_pct,
    CAST(? AS TIMESTAMP) AS updated_at  -- job run time, UTC
FROM completed_orders AS o
JOIN vehicle_recurrence AS r USING (vehicle_id, issue_category)
GROUP BY o.make, o.model, o.issue_category
HAVING COUNT(*) >= ?  -- k-anonymity: small groups never leave the job
ORDER BY o.make, o.model, o.issue_category
"""


def sql_string_literal(path: Path) -> str:
    """Quote a file path as a SQL string literal (COPY ... TO does not accept a ? placeholder).

    Only used for paths built by this script, never for user input.
    """
    return "'" + path.as_posix().replace("'", "''") + "'"


def build_obt(db_path: Path = DB_PATH, parquet_path: Path = PARQUET_PATH) -> int:
    """Run the ETL and write the Parquet snapshot. Returns the number of rows written."""
    if not db_path.exists():
        raise FileNotFoundError(f"{db_path} not found. Run `python -m job.seed_db` first.")

    updated_at = datetime.now(UTC).replace(microsecond=0, tzinfo=None)
    # Write to a temp file and swap it in, so readers never see a half-written snapshot.
    tmp_path = parquet_path.with_suffix(".parquet.tmp")

    with duckdb.connect() as con:
        con.execute("INSTALL sqlite; LOAD sqlite;")
        con.execute(f"ATTACH {sql_string_literal(db_path)} AS oltp (TYPE sqlite, READ_ONLY)")
        con.execute(
            f"COPY ({OBT_SQL}) TO {sql_string_literal(tmp_path)} (FORMAT parquet)",
            [RECURRENCE_WINDOW_DAYS, updated_at, K_ANONYMITY_MIN],
        )
        row_count = con.execute("SELECT COUNT(*) FROM read_parquet(?)", [tmp_path.as_posix()]).fetchone()[0]

    os.replace(tmp_path, parquet_path)
    return row_count


def main() -> None:
    """Entry point for the daily batch job."""
    row_count = build_obt()
    print(
        f"Wrote {PARQUET_PATH.relative_to(PROJECT_ROOT)}: {row_count} groups "
        f"(K_ANONYMITY_MIN={K_ANONYMITY_MIN}, RECURRENCE_WINDOW_DAYS={RECURRENCE_WINDOW_DAYS})"
    )


if __name__ == "__main__":
    main()
