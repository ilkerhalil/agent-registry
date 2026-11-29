FROM ghcr.io/astral-sh/uv:latest AS uv

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

COPY --from=uv /uv /uvx /bin/
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
COPY sql ./sql
COPY catalogs ./catalogs

RUN uv sync --frozen --no-dev

EXPOSE 8100

CMD ["agent-registry", "serve", "--host", "0.0.0.0", "--port", "8100"]
