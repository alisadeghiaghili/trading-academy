# Backend Dockerfile.
# Build from the REPOSITORY ROOT context so the shared analysis library is
# available to the image:
#   docker build -f backend/Dockerfile -t trading-academy-backend .
# (docker-compose.yml already does this.)
FROM python:3.11-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies (runtime only — no dev extras in the image)
COPY backend/pyproject.toml ./
COPY backend/README.md ./
RUN pip install --no-cache-dir .

# Copy application code: the FastAPI app plus the shared analysis library.
# With PYTHONPATH=/app below, `import app` and `import trading_academy`
# resolve to these directories (and to the compose dev mounts) first.
COPY backend/app ./app
COPY backend/alembic ./alembic
COPY backend/alembic.ini ./
COPY shared/trading_academy ./trading_academy

ENV PYTHONPATH=/app \
    PYTHONUNBUFFERED=1

# Create non-root user
RUN useradd -m -u 1000 appuser && chown -R appuser:appuser /app
USER appuser

# Expose port
EXPOSE 8000

# Health check (python:3.11-slim has no curl — probe with the stdlib)
HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; r=urllib.request.urlopen('http://localhost:8000/health', timeout=5); sys.exit(0 if r.status==200 else 1)"

# Run application
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]