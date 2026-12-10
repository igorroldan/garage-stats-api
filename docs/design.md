# Project Blueprint: Public Automotive Statistics API (Garage SaaS)

> English translation of [`design.pt-BR.md`](design.pt-BR.md), the working design document. The internal development roadmap (section 5 of the Portuguese version) is omitted.

## 1. Overview and Goal
Build a **Data Engineering + Back-end** portfolio project that simulates the analytics pipeline of a multi-tenant SaaS for managing auto repair shops (*garages*).

* **Problem solved:** Avoid heavy analytical queries directly on the production transactional database (OLTP), and guarantee privacy/anonymization before exposing public statistics.
* **Solution:** A daily *batch* pipeline extracts data from the simulated relational database, removes sensitive data (PII), aggregates metrics into an **OBT (One Big Table)** in the columnar **Parquet** format, and serves the results through a **public REST API** built with **FastAPI** and **DuckDB** (near-zero cost, no dedicated analytics server).

---

## 2. Architecture Decisions & Tech Stack

* **Transactional database simulation (OLTP):** **SQLite** (`data/garage_saas.db`), modeled with normalized tables (`garages`, `customers`, `vehicles`, `service_orders`) that deliberately contain personal data (names, plates, phones) to make the anonymization step in the ETL visible.
* **Batch processing / ETL:** **Python** scripts (`job/seed_db.py` and `job/build_obt.py`) simulating a nightly routine of extraction, cleaning, PII removal, anonymization by minimum aggregation (`HAVING count >= N`) and daily snapshot generation.
  * `build_obt.py` runs the ETL **as SQL in DuckDB**, without pandas/pyarrow: it reads SQLite with `ATTACH` (DuckDB's `sqlite` extension) and writes Parquet with `COPY ... TO ... (FORMAT parquet)`. Python only orchestrates (paths, constants, parameters).
* **Analytical modeling & storage format:** **OBT (One Big Table)** saved as **Apache Parquet** (`data/garage_stats_obt.parquet`), ready for fast reads with very low storage footprint (simulating object storage such as S3 / Cloudflare R2).
* **Embedded analytical engine:** **DuckDB** embedded in the Python application, querying the `.parquet` file directly with SQL, with no external analytical database running 24/7.
* **Language:** **Python 3.12**, with pinned dependency versions. `requirements.txt` holds only runtime dependencies (ETL + API) and is the only file installed in the Docker image; `requirements-dev.txt` includes `requirements.txt` and adds the test dependencies (`pytest`, `httpx2`).
* **API layer:** **FastAPI** + **Uvicorn**, exposing read-only (`GET`) endpoints with parameter validation, freshness metadata (`updated_at`) and automatic Swagger documentation (`/docs`).
* **Packaging and reproducibility:** **Docker** and **Docker Compose** with two services (`etl` to generate the data and `api` to serve the endpoints) sharing the volume `./data:/app/data`.
  * A single image (`python:3.12-slim`, tag `garage-stats-api`) serves both services; `etl` only overrides the command.
  * Containers run as the unprivileged user `app` (UID 1000). Dependencies and code (`/app`) are owned by root, so the process can only read them. On Linux hosts, the `./data` folder must be writable by UID 1000 (the default user on most distributions); Docker Desktop (Windows/macOS) does not need this.
  * DuckDB's `sqlite` extension is installed at build time, already as `app` (it lives in `~/.duckdb`); the ETL runs with networking disabled (`--network none`).
  * `api` mounts `./data` **read-only** (`:ro`) and has a `healthcheck` calling `/health`.
  * A `.dockerignore` keeps everything except `requirements.txt`, `app/` and `job/` out of the build context (`.venv/`, `data/`, `.git/`, etc.).
* **Version control (Git):** Locally generated files (`*.db`, `*.sqlite`, `data/*.parquet`, `.venv/`) are in `.gitignore`. The repository keeps only reproducible code, `Dockerfile`, `docker-compose.yml` and documentation.

---

## 3. Project Folder Structure

```text
garage-stats-api/                # repository root (local folder with the same name)
├── .github/
│   └── workflows/
│       └── tests.yml            # CI: pytest on every push/PR, Python 3.12
├── app/
│   ├── __init__.py
│   ├── main.py                  # FastAPI instance, healthcheck, 503 handler and public routes
│   ├── schemas.py               # Pydantic response and metadata models
│   └── queries.py               # SQL queries run by DuckDB on the Parquet file
├── job/
│   ├── __init__.py
│   ├── seed_db.py               # Creates and populates the simulated SQLite database (fake data/PII)
│   └── build_obt.py             # Reads SQLite, anonymizes, aggregates and exports garage_stats_obt.parquet
├── docs/
│   ├── design.pt-BR.md          # Original design document (working source)
│   └── design.md                # English translation (without the section 5 roadmap)
├── data/
│   └── .gitkeep                 # Keeps the folder in Git (.db and .parquet files are ignored)
├── tests/
│   ├── __init__.py              # Lets `pytest` find the app/ and job/ packages from the root
│   ├── conftest.py              # Fixtures: runs seed + build_obt in a temporary folder
│   ├── test_api.py              # Endpoint tests (status codes, filters, 503 without Parquet)
│   └── test_privacy.py          # Ensures no PII and k-anonymity compliance in the Parquet
├── CLAUDE.md                    # Instructions for Claude Code
├── .gitignore
├── .dockerignore
├── Dockerfile
├── docker-compose.yml
├── requirements.txt             # Runtime dependencies (installed in the image)
├── requirements-dev.txt         # Runtime + test dependencies (local and CI)
├── LICENSE                      # MIT License
└── README.md
```

> CI was added after the initial delivery, in a separate commit (see section 4.4).

---

## 4. Functional Requirements and Business Rules

### 4.1. Simulated Source Database (`job/seed_db.py`)

Create the relational tables in `data/garage_saas.db`:

| Table | Columns | PII |
|---|---|---|
| `garages` | `id, business_name, city, county` | `business_name` |
| `customers` | `id, full_name, phone, email` | `full_name, phone, email` |
| `vehicles` | `id, customer_id, license_plate, make, model, year` | `license_plate` |
| `service_orders` | `id, garage_id, vehicle_id, service_type, issue_category, total_amount, created_at, status` | — |

**Seed parameters (decided):**

* **Reproducibility:** `Faker` with a fixed seed (`SEED = 42`) and `random.seed(42)`. Running the script twice produces the same database. Dates are offsets from the **run date at midnight UTC** (not the current time): on the same day the file is byte-for-byte identical; on another day, the same rows appear with shifted dates.
* **Volume:** ~20 garages, ~600 customers, ~800 vehicles and **1,500 service orders**.
* **Period:** `created_at` spread over the **last 12 months** from the run date.
* **Location:** Irish cities/counties (e.g. Galway, Dublin, Cork, Athlone, Limerick); Irish-format phones and plates (e.g. `241-G-1234`).
* **Makes/models:** fixed, realistic catalog (e.g. Toyota Corolla, Volkswagen Golf, Ford Focus, Hyundai Tucson, Skoda Octavia), with a deliberately uneven distribution so some rare models fall below the k-anonymity threshold.
* **`issue_category`:** `brakes`, `engine`, `electrical`, `suspension`, `transmission`, `tyres`, `exhaust`, `cooling`, `nct_prep`, `routine_service` (with uneven weights; `routine_service`, `tyres` and `brakes` are the most common).
* **`service_type` and `total_amount`:** each category has a fixed list of services (e.g. `brakes` → `brake pads replacement`) and a price range in EUR (e.g. `transmission` 300–2500); the amount is drawn from that range.
* **`created_at`:** ISO-8601 text in UTC (`YYYY-MM-DD HH:MM:SS`), since SQLite has no native timestamp type.
* **`status`:** `completed` (~85%), `cancelled` (~10%), `in_progress` (~5%).
* **Simulated recurrence:** about 20% of vehicles come back with the **same** `issue_category` within 90 days, so the recurrence metric has signal.

### 4.2. Batch Pipeline and Anonymization (`job/build_obt.py`)

1. Read the SQLite data through DuckDB (`INSTALL sqlite; LOAD sqlite; ATTACH 'data/garage_saas.db' AS oltp (TYPE sqlite, READ_ONLY)`).
2. Consider **only** orders with `status = 'completed'`.
3. **Privacy rule (GDPR / anonymization):**
   * Completely drop `full_name`, `phone`, `email`, `license_plate`, `business_name` and every individual ID (`vehicle_id` is used only internally to compute recurrence and does not reach the output).
   * Apply simple k-anonymity through a single constant `K_ANONYMITY_MIN = 3`: every group with `total_occurrences < K_ANONYMITY_MIN` is removed from the OBT.
4. Write `data/garage_stats_obt.parquet` with `COPY (...) TO ... (FORMAT parquet)` (overwrites the previous snapshot). The write goes to `garage_stats_obt.parquet.tmp` and is then swapped in with `os.replace`, so the API never reads a half-written file.

Constants and values (`RECURRENCE_WINDOW_DAYS`, `updated_at`, `K_ANONYMITY_MIN`) enter the query as `?` parameters; only file paths (generated by the script itself, never user input) are passed as literals, because `ATTACH`/`COPY ... TO` do not accept placeholders.

**OBT structure** — grain: **one row per (`make`, `model`, `issue_category`)**.

| Column | Type | Definition |
|---|---|---|
| `make` | string | Vehicle make |
| `model` | string | Vehicle model |
| `issue_category` | string | Issue category |
| `total_occurrences` | int | Number of completed orders in the group (always `>= K_ANONYMITY_MIN`) |
| `distinct_vehicles` | int | Number of distinct vehicles in the group |
| `avg_ticket_amount` | float | Average `total_amount`, 2 decimal places |
| `recurrence_rate_pct` | float | See definition below, 0–100, 1 decimal place |
| `updated_at` | timestamp (UTC) | Job run time, to the second; stored as a timezone-naive `TIMESTAMP` holding the UTC value |

Integers are stored as `BIGINT` and decimals as `DOUBLE`. Rounding uses DuckDB's `ROUND` (`.5` ties round away from zero). Rows in the file are ordered by `make, model, issue_category`.

**Definition of `recurrence_rate_pct` (decided):**

> Percentage of the group's distinct vehicles that had **2 or more completed orders of the same `issue_category` no more than 90 days apart** between consecutive orders.
>
> `recurrence_rate_pct = 100 × vehicles_with_recurrence / distinct_vehicles`

The 90-day window lives in a constant (`RECURRENCE_WINDOW_DAYS = 90`).

### 4.3. Public API Endpoints (`app/main.py`)

All endpoints read the **same OBT** (keeping the One Big Table concept); they differ in aggregation and ordering. Every `/stats/*` response includes `updated_at` and `count`. If the Parquet file does not exist, the API responds **503** with a clear message.

| Endpoint | Question it answers | Parameters (validated with `Query`) | Ordering |
|---|---|---|---|
| `GET /health` | Is the API up and does the data exist? | — | — |
| `GET /stats/makes` | Which makes are serviced the most? | `limit` (1–50, default 10) | `total_occurrences` desc |
| `GET /stats/models` | Volume and average ticket per model | `make`, `issue_category` (optional, case-insensitive), `limit` (1–100, default 20) | `total_occurrences` desc |
| `GET /stats/recurrences` | Where do problems come back the most? | `make`, `issue_category` (optional), `min_occurrences` (default 5, minimum `K_ANONYMITY_MIN`), `limit` (1–100, default 20) | `recurrence_rate_pct` desc |

* `/health` returns `status`, `dataset_available` (bool) and `updated_at` (or `null`). It returns 200 even without the Parquet file, so the container is considered alive.
* `/stats/makes` sums `total_occurrences` and computes `avg_ticket_amount` weighted by occurrences, aggregating all of the make's categories.
* `/stats/recurrences` uses `min_occurrences` to prevent small groups from reaching the top with 100% rates.

**API (`app/main.py` and `app/schemas.py`) — decided details:**

* `/stats/*` responses use the envelope `{ "updated_at", "count", "data": [...] }`.
* `updated_at` is serialized as ISO-8601 with an explicit UTC offset (e.g. `2026-12-10T10:18:10Z`).
* Out-of-range parameters return **422** (FastAPI's default validation). `make` and `issue_category` accept 1–50 characters; values that do not exist return 200 with `count: 0`.
* Without the Parquet file, `/stats/*` returns **503** with `{"detail": "Dataset not available yet: ..."}`, through an exception handler for `DatasetNotFoundError`.
* The lower bound of `min_occurrences` uses the same `K_ANONYMITY_MIN` imported from `job/build_obt.py` (single constant).

**Query layer (`app/queries.py`) — decided details:**

* Each function opens an in-memory DuckDB, reads `read_parquet($path)` and uses **named parameters** (`$make`, `$limit`, …) for everything, including the file path. An optional `None` filter matches everything; comparison via `lower()`.
* If the Parquet file does not exist, the functions raise `DatasetNotFoundError`, which the API turns into a 503. `get_updated_at` returns `None` in that case (used by `/health`).
* Fields per endpoint:
  * `/stats/makes`: `make`, `total_occurrences`, `avg_ticket_amount`. `distinct_vehicles` is not summed across OBT rows, since the same vehicle can appear in several categories.
  * `/stats/models`: one row per (`make`, `model`), aggregating the categories that pass the filter: `make`, `model`, `total_occurrences`, `avg_ticket_amount`.
  * `/stats/recurrences`: OBT rows as they are: `make`, `model`, `issue_category`, `total_occurrences`, `distinct_vehicles`, `recurrence_rate_pct`.
* Aggregated `avg_ticket_amount` = `SUM(avg × occurrences) / SUM(occurrences)`, rounded to 2 decimal places. Because it starts from already-rounded averages, it may differ from the raw average by up to ~0.005.
* The default Parquet path (`PARQUET_PATH`) is read at call time, so tests can point to a different file.
* Deterministic tie-breaks: after the main ordering, `total_occurrences` desc (recurrences only), then `make`, `model`, `issue_category` alphabetically.

### 4.4. Tests (`tests/`)

* Tests never use the `data/` folder: a session fixture runs the real pipeline (`seed_db.main` + `build_obt.build_obt`) in a temporary folder, and the API is pointed at that Parquet file. For the 503 scenario, the API is pointed at a non-existent file.
* `test_api.py`: `/health` with and without data, 503 on every `/stats/*` without Parquet, envelope (`updated_at` in UTC, `count`), ordering, case-insensitive filters, unknown or malicious filter (`count: 0`), `Query` bounds (422 outside, 200 at the edges).
* `test_privacy.py`: no PII column, no ID column (`id`/`*_id`), columns exactly equal to an allowlist (a new column requires review), every group with `total_occurrences >= K_ANONYMITY_MIN`, small groups that exist in the source do not appear in the Parquet, no PII value from the source appears in the Parquet, and metrics within valid ranges.
* Tests do not compare averages against exact values, because of the rounding rules (section 4.2).
* Starlette's `TestClient` uses `httpx2` (using `httpx` is deprecated and emits a warning).
* **CI:** `.github/workflows/tests.yml` runs on every `push` and `pull_request`, on `ubuntu-latest` with Python 3.12: it installs `requirements-dev.txt` (with pip caching) and runs `python -m pytest -q`. Minimal permissions (`contents: read`). The README shows the workflow badge.
