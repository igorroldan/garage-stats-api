# Garage Stats API

[![Tests](https://github.com/igorroldan/garage-stats-api/actions/workflows/tests.yml/badge.svg)](https://github.com/igorroldan/garage-stats-api/actions/workflows/tests.yml)

Public automotive repair statistics served from an anonymized analytics snapshot, built by a daily batch ETL.

A portfolio project (**Data Engineering + Back-end**) that simulates the analytics pipeline of a multi-tenant SaaS for auto repair shops: a nightly job reads the transactional database, strips personal data, aggregates the result into a **One Big Table in Parquet**, and a read-only **FastAPI + DuckDB** API answers questions like *"which models come back to the garage with the same problem?"*. There is no analytics server: the API queries the Parquet file directly.

## Key design decisions

- **Separate batch OLTP → OLAP pipeline**, instead of querying the transactional database → production is protected from heavy analytical queries → data can be up to 24h old.
- **One Big Table** instead of a star schema → each endpoint is a simple, fast query over one file → redundant data and less flexibility for new kinds of analysis.
- **Parquet** instead of CSV or a database → columnar, compressed, ready for object storage (S3/R2) → not editable row by row; each run rewrites the snapshot.
- **Embedded DuckDB** instead of Postgres or a warehouse → near-zero infrastructure cost, and the whole ETL is plain SQL (SQLite `ATTACH` → Parquet `COPY`, no pandas) → not suited for concurrent writes or very large volumes.
- **Anonymization in the ETL** (PII removal + k-anonymity with `K_ANONYMITY_MIN = 3`) → the API never touches personal data → rare groups disappear from the statistics.

## How it works

```mermaid
flowchart LR
    A["seed_db.py<br/>fake garages, customers,<br/>vehicles, service orders"] --> B[("SQLite (OLTP)<br/>garage_saas.db<br/>contains PII")]
    B -->|"DuckDB ATTACH<br/>(read-only)"| C["build_obt.py<br/>completed orders only<br/>drop PII and IDs<br/>aggregate + k-anonymity"]
    C -->|"COPY ... FORMAT parquet"| D[("garage_stats_obt.parquet<br/>One Big Table<br/>no PII")]
    D -->|"read_parquet()"| E["FastAPI + DuckDB<br/>read-only API"]
    E --> F(["GET /stats/*"])
```

1. **`job/seed_db.py`** builds a reproducible SQLite database (Faker seed 42) with 20 Irish garages, 600 customers, 800 vehicles and 1,500 service orders over the last 12 months. It deliberately contains names, phones, emails and licence plates.
2. **`job/build_obt.py`** runs the ETL as SQL inside DuckDB. It keeps only `completed` orders, never selects PII, computes the metrics per (`make`, `model`, `issue_category`), drops every group with fewer than 3 orders, and atomically replaces `data/garage_stats_obt.parquet`.
3. **`app/`** serves the snapshot. Every query is parameterized, and the API returns **503** until the first snapshot exists.

### The OBT

One row per (`make`, `model`, `issue_category`):

| Column | Meaning |
|---|---|
| `make`, `model`, `issue_category` | Group key |
| `total_occurrences` | Completed orders in the group (always `>= 3`) |
| `distinct_vehicles` | Distinct vehicles in the group |
| `avg_ticket_amount` | Average order amount (EUR) |
| `recurrence_rate_pct` | % of the group's vehicles with 2+ completed orders of the same category within 90 days |
| `updated_at` | When the job ran (UTC) |

## Privacy (GDPR)

- **No personal data leaves the ETL.** `full_name`, `phone`, `email`, `license_plate`, `business_name` and all individual IDs are never written. `vehicle_id` is used only inside the job to compute recurrence.
- **k-anonymity.** Any group with fewer than `K_ANONYMITY_MIN = 3` orders is suppressed. The seed creates rare models on purpose, so this rule visibly removes groups (26 of 159 in the default dataset).
- **Small-group protection in the API.** `/stats/recurrences` requires `min_occurrences` (default 5, never below 3), so tiny groups with 100% rates do not dominate the ranking.
- **Enforced by tests.** `tests/test_privacy.py` fails if a PII column, an ID column, a PII value or a group below the threshold appears in the Parquet.

## API

Interactive docs: **http://localhost:8000/docs**

| Endpoint | Question | Parameters | Sorted by |
|---|---|---|---|
| `GET /health` | Is the API up, and is there data? | — | — |
| `GET /stats/makes` | Which makes are serviced the most? | `limit` (1–50, default 10) | `total_occurrences` desc |
| `GET /stats/models` | Volume and average ticket per model | `make`, `issue_category` (optional, case-insensitive), `limit` (1–100, default 20) | `total_occurrences` desc |
| `GET /stats/recurrences` | Where do problems come back the most? | `make`, `issue_category` (optional), `min_occurrences` (≥ 3, default 5), `limit` (1–100, default 20) | `recurrence_rate_pct` desc |

- Invalid parameters return **422**.
- Before the first ETL run, `/stats/*` returns **503** (`"Dataset not available yet: ..."`), while `/health` still returns 200 with `"dataset_available": false`.

### Example responses

`GET /stats/recurrences?limit=3`

```json
{
  "updated_at": "2026-12-10T11:11:40Z",
  "count": 3,
  "data": [
    {
      "make": "Volkswagen",
      "model": "Passat",
      "issue_category": "engine",
      "total_occurrences": 9,
      "distinct_vehicles": 6,
      "recurrence_rate_pct": 50.0
    },
    {
      "make": "Mazda",
      "model": "MX-5",
      "issue_category": "routine_service",
      "total_occurrences": 8,
      "distinct_vehicles": 4,
      "recurrence_rate_pct": 50.0
    },
    {
      "make": "Hyundai",
      "model": "Tucson",
      "issue_category": "engine",
      "total_occurrences": 15,
      "distinct_vehicles": 10,
      "recurrence_rate_pct": 40.0
    }
  ]
}
```

`GET /stats/makes?limit=3`

```json
{
  "updated_at": "2026-12-10T11:11:40Z",
  "count": 3,
  "data": [
    { "make": "Toyota", "total_occurrences": 287, "avg_ticket_amount": 462.07 },
    { "make": "Volkswagen", "total_occurrences": 214, "avg_ticket_amount": 459.83 },
    { "make": "Ford", "total_occurrences": 193, "avg_ticket_amount": 480.91 }
  ]
}
```

`GET /stats/models?make=toyota&issue_category=brakes`

```json
{
  "updated_at": "2026-12-10T11:11:40Z",
  "count": 2,
  "data": [
    { "make": "Toyota", "model": "Corolla", "total_occurrences": 26, "avg_ticket_amount": 307.73 },
    { "make": "Toyota", "model": "Yaris", "total_occurrences": 18, "avg_ticket_amount": 351.16 }
  ]
}
```

`GET /health`

```json
{ "status": "ok", "dataset_available": true, "updated_at": "2026-12-10T11:11:40Z" }
```

Dates depend on the day the ETL runs: the data covers the 12 months before the run.

## Running it

### With Docker (one command)

```bash
docker compose up --build
```

1. The `etl` service seeds the database, builds the Parquet snapshot and exits.
2. The `api` service starts only after `etl` exits successfully. It mounts `./data` read-only.
3. Open http://localhost:8000/docs.

The image installs DuckDB's `sqlite` extension at build time, so the ETL needs no network at runtime.

Both containers run as the unprivileged user `app` (UID 1000), and the application code is read-only for that user. On a Linux host, `./data` must be writable by UID 1000; this is already the case if your user is the first one on the machine. Docker Desktop (Windows/macOS) needs nothing.

### Without Docker

Requires Python 3.12.

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows  (Linux/macOS: source .venv/bin/activate)
python -m pip install -r requirements-dev.txt   # runtime + test dependencies

python -m job.seed_db                       # -> data/garage_saas.db
python -m job.build_obt                     # -> data/garage_stats_obt.parquet
python -m uvicorn app.main:app --reload     # -> http://localhost:8000/docs
```

Commands are written as `python -m <tool>` on purpose: it always uses the active virtualenv's interpreter, and it works where security policies (such as Windows Smart App Control) block the unsigned `.exe` launchers pip creates.

## Tests

```bash
python -m pytest -q
```

Test tools (`pytest`, `httpx2`) are in `requirements-dev.txt`, which includes `requirements.txt`. The Docker image installs only `requirements.txt`.

GitHub Actions ([`.github/workflows/tests.yml`](.github/workflows/tests.yml)) runs the same suite on Python 3.12 for every push and pull request.

The test suite runs the real pipeline in a temporary folder and never touches `data/`.

- **`tests/test_api.py`** covers:
  - status codes, including 503 without data;
  - the response envelope;
  - ordering and case-insensitive filters;
  - SQL-injection-style input;
  - `Query` bounds (422 outside the limits, 200 at the edges).
- **`tests/test_privacy.py`** covers:
  - no PII or ID columns;
  - an exact column allowlist;
  - no PII values;
  - k-anonymity on every group;
  - suppression of the small groups that exist in the source data.

## Project structure

```text
app/        FastAPI app (main.py), response schemas, DuckDB queries over the Parquet file
job/        seed_db.py (fake OLTP database) and build_obt.py (ETL -> Parquet)
tests/      API and privacy tests (run by GitHub Actions on every push/PR)
docs/       Full design document (English and Portuguese)
data/       Generated files (git-ignored)
```

## Stack

Python 3.12 · SQLite · DuckDB · Apache Parquet · FastAPI · Uvicorn · Pydantic · Faker · pytest · Docker Compose

## Design documentation

The full design (data model, metric definitions, privacy rules, API contract and the decisions made during development) is in:

- [`docs/design.md`](docs/design.md) (English)
- [`docs/design.pt-BR.md`](docs/design.pt-BR.md) (Portuguese, the working version)

## License

[MIT](LICENSE)
