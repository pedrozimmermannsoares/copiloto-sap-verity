FROM python:3.12-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/lib

WORKDIR /app

RUN groupadd --system app \
    && useradd --system --gid app --home-dir /home/app --create-home app \
    && mkdir -p /app/lib /app/data \
    && chown -R app:app /app

COPY pyproject.toml ./
COPY src ./src

# Install the package in a fixed application-local target so the runtime can
# resolve its repository-relative config and prototype assets from /app.
RUN python -m pip install --no-cache-dir --target /app/lib .

COPY config ./config
COPY docs/mockup ./docs/mockup
COPY prompts ./prompts
COPY schemas ./schemas
COPY replay ./replay
COPY kb ./kb
COPY fixtures ./fixtures

RUN chown -R app:app /app

USER app

EXPOSE 8000

CMD ["python", "-m", "uvicorn", "copilot.api:app", "--host", "0.0.0.0", "--port", "8000"]


FROM runtime AS test

USER root

COPY tests ./tests
RUN python -m pip install --no-cache-dir --upgrade --target /app/lib ".[dev]" \
    && chown -R app:app /app

USER app

CMD ["python", "-m", "pytest", "-q", "tests"]
