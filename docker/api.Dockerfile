# syntax=docker/dockerfile:1
# api image. Build from the repository root:
#   docker build -f docker/api.Dockerfile -t screener-api .
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

RUN useradd --system --uid 1000 --no-create-home --home-dir /nonexistent screener
WORKDIR /app

# --locked fails the build when uv.lock is out of date; --no-dev skips the dev group.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY src ./src
RUN uv sync --locked --no-dev

USER screener
ARG SCREENER_ALGORITHM_COMMIT=""
ENV SCREENER_HOST=0.0.0.0 \
    SCREENER_PORT=8000 \
    SCREENER_ALGORITHM_COMMIT=${SCREENER_ALGORITHM_COMMIT}
EXPOSE 8000
CMD ["screener-api"]
