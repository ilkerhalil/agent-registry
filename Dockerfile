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
# SDK tag or commit; immutable by default so rebuilding a release image is reproducible.
ARG SDK_REF=refs/tags/v0.2.0
RUN python -c "import io, tarfile, urllib.request; \
url = 'https://codeload.github.com/ilkerhalil/agent-registry-sdk/tar.gz/' + '${SDK_REF}'; \
tarfile.open(fileobj=io.BytesIO(urllib.request.urlopen(url).read())).extractall('/tmp/sdk')" \
 && mv /tmp/sdk/agent-registry-sdk-* /agent-registry-sdk

RUN uv sync --frozen --no-dev

EXPOSE 8100

CMD ["docket", "serve", "--host", "0.0.0.0", "--port", "8100"]
