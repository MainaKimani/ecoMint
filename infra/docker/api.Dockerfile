# One image for the API, Celery worker and Celery beat.
FROM python:3.12-slim-trixie AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    UV_PROJECT_ENVIRONMENT=/opt/venv PATH=/opt/venv/bin:$PATH
# GDAL/GEOS/PROJ are needed by GeoDjango.
RUN apt-get update \
 && apt-get install -y --no-install-recommends gdal-bin \
 && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv
WORKDIR /app

FROM base AS dev
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen
COPY backend/ ./

FROM base AS prod
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev
COPY backend/ ./
# Settings refuse to load without their secrets; placeholders suffice for collectstatic.
RUN useradd --system --uid 10001 app \
 && DJANGO_SETTINGS_MODULE=config.settings.prod DJANGO_SECRET_KEY=build POSTGRES_PASSWORD=build \
    FIELD_ENCRYPTION_KEYS=build FIELD_HASH_KEY=build S3_ENDPOINT_URL=build S3_PUBLIC_URL=build \
    S3_ACCESS_KEY=build S3_SECRET_KEY=build \
    python manage.py collectstatic --noinput
USER app
EXPOSE 8000
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3"]
