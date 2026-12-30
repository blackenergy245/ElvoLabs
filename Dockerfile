FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/srv/elvolabs/data \
    CARBON_DATA_DIR=/srv/elvolabs/data

WORKDIR /srv/elvolabs

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

# Copy unified ElvoLabs platform, integrated CarbonOS, and ScholarOS reference agents
COPY elvolabs ./elvolabs
COPY app ./app
COPY static ./static
COPY alembic.ini ./alembic.ini
COPY alembic ./alembic
COPY .env.example ./.env.example

RUN mkdir -p /srv/elvolabs/data/uploads \
             /srv/elvolabs/data/vectors \
             /srv/elvolabs/data/scholaros/uploads \
             /srv/elvolabs/data/scholaros/vectors && \
    useradd --create-home --uid 10001 elvolabs && \
    chown -R elvolabs:elvolabs /srv/elvolabs

USER elvolabs

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 \
    CMD curl -f http://127.0.0.1:${PORT:-8000}/api/health || exit 1

CMD ["sh", "-c", "alembic upgrade head || true; uvicorn elvolabs.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
