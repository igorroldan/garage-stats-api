# CLAUDE.md — Garage Stats API

Portfolio project: daily batch ETL (SQLite OLTP -> anonymized OBT in Parquet) served by a read-only FastAPI + DuckDB API.

**The full blueprint is the source of truth:** @docs/design.pt-BR.md
Read it before any task. If a request conflicts with it, point out the conflict and ask before diverging.

## How to work in this repo
- Follow the roadmap in docs/design.pt-BR.md section 5 **one step at a time**. Finish a step, run it, show me the result, then stop.
- Do not start the next step without my OK.
- **Never run `git add`, `git commit` or `git push` on your own.** I review and commit every step myself.
- At the end of each step, stop and give me:
  1. A short summary of what was created/changed and why.
  2. How to verify it (the command to run and the expected output).
  3. The commit command ready to copy, using the exact message from the roadmap, e.g. `git add . ; git commit -m "chore: setup initial project structure and dependencies"`.
- Only commit yourself if I explicitly say so for that step (e.g. "pode commitar").
- Keep it simple: this is a portfolio piece, readability beats cleverness. No extra frameworks, ORMs or layers not listed in the blueprint.
- When adding a dependency, pin its version: runtime deps go in `requirements.txt`, test/dev-only deps in `requirements-dev.txt`.

## Stack and conventions
- Python 3.12, type hints everywhere, PEP 8. Small functions with docstrings.
- Paths: build them from the project root with `pathlib`; never hardcode absolute paths (dev machine is Windows, containers are Linux).
- Fake data: use `Faker` with a fixed seed so `seed_db.py` is reproducible.
- DuckDB: always use parameterized queries (`?` placeholders). Never build SQL with f-strings from user input.
- API: validate every query param with `Query(...)` (bounds on `limit`, etc.). Return 503 with a clear message if the Parquet file does not exist yet.
- Code, comments, README and commit messages in **English** (Conventional Commits).

## Non-negotiable privacy rules
- The Parquet output must never contain: `full_name`, `phone`, `email`, `license_plate`, `business_name`, or any individual ID.
- Minimum aggregation threshold lives in one constant (`K_ANONYMITY_MIN = 3`) and is applied to every aggregated group.
- `tests/test_privacy.py` must fail if any PII column appears in the Parquet or any group is below the threshold.

## Commands
Always call tools as `python -m <tool>` (uvicorn, pytest, pip). On this Windows machine, Smart App Control blocks the unsigned `.exe` launchers that pip creates in `.venv\Scripts`. Use the same form in the README.

```bash
# local (no Docker)
python -m venv .venv
.venv\Scripts\activate          # Windows  (Linux/Mac: source .venv/bin/activate)
python -m pip install -r requirements-dev.txt   # runtime + tests
python -m job.seed_db
python -m job.build_obt
python -m uvicorn app.main:app --reload    # docs at http://localhost:8000/docs
python -m pytest -q

# Docker
docker compose up --build
```

## Documentation
- `docs/design.pt-BR.md` is the working design doc. If a decision changes during development, update it in the same step and tell me.
- A design-doc change goes in the **same commit** as the code that motivated it; mention it in the step summary. A doc-only change (no code) gets its own commit: `docs: update design decisions (<what changed>)`.
- Do not create `docs/design.md` (English) before step 7.

## Decided rules (details in docs/design.pt-BR.md section 4)
- Only `status = 'completed'` orders feed the OBT.
- OBT grain: one row per (`make`, `model`, `issue_category`).
- `recurrence_rate_pct` = % of distinct vehicles in the group with 2+ completed orders of the same `issue_category` within `RECURRENCE_WINDOW_DAYS = 90`.
- All endpoints read the same OBT. `/stats/recurrences` sorts by `recurrence_rate_pct` and requires `min_occurrences` (default 5).
- Seed: Faker seed 42, 1,500 service orders over the last 12 months, Irish locations.

If something is not covered by docs/design.pt-BR.md, ask before deciding.
