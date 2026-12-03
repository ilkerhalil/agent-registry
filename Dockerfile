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

# İstemci sözleşmesi kardeş pakette; imaj onu pinlenmiş ref'ten çeker (git gerekmez).
ARG SDK_REF=main
RUN python -c "import io, tarfile, urllib.request; \
url = 'https://codeload.github.com/ilkerhalil/agent-registry-sdk/tar.gz/refs/heads/' + '${SDK_REF}'; \
tarfile.open(fileobj=io.BytesIO(urllib.request.urlopen(url).read())).extractall('/tmp/sdk')" \
 && mv /tmp/sdk/agent-registry-sdk-* /agent-registry-sdk

RUN uv sync --frozen --no-dev

EXPOSE 8100

CMD ["agent-registry", "serve", "--host", "0.0.0.0", "--port", "8100"]
