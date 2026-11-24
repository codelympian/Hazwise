# One image for both the API and the worker. Compose picks the command.
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /uvx /bin/

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"

WORKDIR /app

# Dependencies first, so code changes don't invalidate this layer.
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --no-install-project

COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app

# Writable dirs for uploads and the model cache, owned by the app user. Docker copies
# this ownership into a *new* named volume the first time it's mounted.
RUN useradd --create-home --uid 1000 safeops \
    && mkdir -p /app/storage /models \
    && chown safeops:safeops /app/storage /models
ENV STORAGE_LOCAL_PATH=/app/storage \
    MODEL_CACHE_DIR=/models
USER safeops

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
