# Build from the repository root: docker build -f apps/api/Dockerfile -t prompt-puzzle-api .
FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

FROM python:3.15.3-slim-trixie@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a AS builder
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /build
# Dependencies first, so that source changes do not invalidate this layer.
COPY pyproject.toml uv.lock .python-version ./
COPY apps/api/pyproject.toml apps/api/
# uv needs every workspace member's metadata to check the lock; only the API is installed.
COPY evals/pyproject.toml evals/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --package prompt-puzzle-api --no-install-workspace
COPY apps/api apps/api
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --package prompt-puzzle-api --no-editable
# The tokenizer vocabulary, fetched now and checked against tiktoken's built-in hash, so the
# container never downloads anything at run time.
ENV TIKTOKEN_CACHE_DIR=/app/tiktoken
RUN /app/.venv/bin/python -c "import tiktoken; tiktoken.get_encoding('o200k_base')"

FROM python:3.15.3-slim-trixie@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TIKTOKEN_CACHE_DIR=/app/tiktoken
# Debian security fixes newer than the pinned base image. pip is not needed at run time, and
# removing it also removes the outdated setuptools it bundles.
RUN apt-get update \
    && apt-get upgrade -y \
    && rm -rf /var/lib/apt/lists/* /usr/local/bin/pip* /usr/local/lib/python3.15/site-packages/pip*
WORKDIR /app
COPY --from=builder /app/.venv .venv
COPY --from=builder /app/tiktoken tiktoken
COPY apps/api/alembic.ini .
USER 10001:10001
EXPOSE 8000
# Connections stay open longer than callers and the ingress keep them, so that none is closed
# just as a request arrives on it.
CMD ["uvicorn", "--factory", "prompt_puzzle.main:create_app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--timeout-keep-alive", "75"]
