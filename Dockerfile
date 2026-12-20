# One image for every labapi worker (storage consumer, notifier, monitor).
# The command picks the worker, for example: docker run dwl-labapi:dev labapi.notifier
# Build with `just image-build`. Dev-only: no secrets are baked in, config comes from env vars.

FROM python:3.13.9-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.11.32 /uv /usr/local/bin/uv
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# The workspace lists three packages, so uv needs all three project files to read the lockfile.
COPY pyproject.toml uv.lock ./
COPY packages/cli/pyproject.toml packages/cli/pyproject.toml
COPY packages/warehouse/pyproject.toml packages/warehouse/pyproject.toml
COPY apps/api apps/api
RUN uv sync --frozen --no-dev --no-editable --package labapi

FROM python:3.13.9-slim AS runtime
RUN useradd --system --uid 10001 --no-create-home worker
COPY --from=build /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
USER 10001
ENTRYPOINT ["python", "-m"]
CMD ["labapi.consumer"]
