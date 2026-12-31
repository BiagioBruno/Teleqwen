FROM ghcr.io/astral-sh/uv:python3.13-trixie-slim AS build
WORKDIR /app
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_PYTHON=/usr/local/bin/python3
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --no-install-project
COPY src ./src
RUN uv sync --locked --no-dev --no-editable

FROM python:3.13-slim-trixie
WORKDIR /app
COPY --from=build /app/.venv ./.venv
COPY docker/mcp.json ./mcp.json
RUN useradd --uid 1000 --no-create-home bot
USER bot
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1
CMD ["teleqwen"]
