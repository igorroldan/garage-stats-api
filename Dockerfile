# One image for both services: `etl` (seed + build_obt) and `api` (uvicorn).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Runtime dependencies only; test tools live in requirements-dev.txt.
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt

# Install DuckDB's sqlite extension at build time, so the ETL needs no network at runtime.
RUN python -c "import duckdb; duckdb.execute('INSTALL sqlite')"

COPY app/ app/
COPY job/ job/

EXPOSE 8000

# Default command runs the API; the etl service overrides it in docker-compose.yml.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
