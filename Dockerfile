# One image for both services: `etl` (seed + build_obt) and `api` (uvicorn).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Unprivileged user. UID 1000 matches the default user on most Linux hosts,
# so the ETL can write to the bind-mounted ./data folder.
RUN useradd --create-home --uid 1000 app

WORKDIR /app

# Runtime dependencies only; test tools live in requirements-dev.txt.
# Installed as root into the system site-packages (read-only for the app user).
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt

# Application code is owned by root: the app user can read it but not change it.
COPY app/ app/
COPY job/ job/

USER app

# Install DuckDB's sqlite extension at build time, as the app user (it lives in
# ~/.duckdb), so the ETL needs no network at runtime.
RUN python -c "import duckdb; duckdb.execute('INSTALL sqlite')"

EXPOSE 8000

# Default command runs the API; the etl service overrides it in docker-compose.yml.
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
