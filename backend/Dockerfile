# syntax=docker/dockerfile:1.7
# One image for the API and the Celery worker; the command decides the role.
FROM python:3.13-slim-bookworm AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"

RUN pip install --no-cache-dir uv==0.9.5

# Fonts with currency signs (₦, ₵, ₹) for PDF report exports.
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project

COPY . .
# Precompiled bytecode: a cold start then skips compiling the app's modules.
RUN DJANGO_ENV=development python manage.py collectstatic --noinput \
    && python -m compileall -q -j 0 config core modules

# Never run as root.
RUN useradd --system --uid 10001 --home /app app && chown -R app /app
USER app

EXPOSE 8000
# Settings (port, workers, preload) come from gunicorn.conf.py.
CMD ["gunicorn", "config.wsgi:application", "--config", "gunicorn.conf.py"]
