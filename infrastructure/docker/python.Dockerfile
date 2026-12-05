# syntax=docker/dockerfile:1
# Imagem única com um estágio final por aplicação. O contexto de build é a raiz do repositório.

FROM python:3.12-slim-trixie AS base
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=0 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    UV_SYSTEM_CERTS=1 \
    SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt \
    REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt \
    PATH="/app/.venv/bin:$PATH"
COPY --from=ghcr.io/astral-sh/uv:0.13.6 /uv /usr/local/bin/uv
# CAs opcionais da máquina: necessárias se um antivírus ou proxy inspeciona o HTTPS.
COPY --from=extra_ca . /usr/local/share/ca-certificates/
RUN update-ca-certificates
RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin clipforge \
    && install -d -o clipforge -g clipforge /data/media /data/models
WORKDIR /app
# Os manifestos vêm antes do código para manter as dependências em cache.
COPY pyproject.toml uv.lock ./
COPY apps/api/pyproject.toml apps/api/pyproject.toml
COPY apps/worker/pyproject.toml apps/worker/pyproject.toml
COPY packages/ai/pyproject.toml packages/ai/pyproject.toml
COPY packages/core/pyproject.toml packages/core/pyproject.toml
COPY packages/storage/pyproject.toml packages/storage/pyproject.toml
COPY packages/transcription/pyproject.toml packages/transcription/pyproject.toml
COPY packages/video/pyproject.toml packages/video/pyproject.toml
COPY packages/youtube/pyproject.toml packages/youtube/pyproject.toml

FROM base AS api
RUN uv sync --frozen --no-dev --no-install-workspace --package clipforge-api
COPY packages/core packages/core
COPY packages/storage packages/storage
COPY packages/youtube packages/youtube
COPY apps/api apps/api
RUN uv sync --frozen --no-dev --package clipforge-api
USER clipforge
EXPOSE 8000
CMD ["uvicorn", "clipforge_api.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]

FROM base AS worker
RUN apt-get update \
    && apt-get install --yes --no-install-recommends ffmpeg fonts-montserrat fonts-inter \
    && rm -rf /var/lib/apt/lists/*
RUN uv sync --frozen --no-dev --no-install-workspace --package clipforge-worker
COPY packages/ai packages/ai
COPY packages/core packages/core
COPY packages/storage packages/storage
COPY packages/transcription packages/transcription
COPY packages/video packages/video
COPY packages/youtube packages/youtube
COPY assets/brand assets/brand
COPY apps/worker apps/worker
RUN uv sync --frozen --no-dev --package clipforge-worker
USER clipforge
CMD ["celery", "-A", "clipforge_worker.app", "worker", "--queues", "default,ai,publish", "--loglevel", "INFO"]

FROM base AS test
# Os testes de mídia usam o FFmpeg de verdade, com arquivos gerados na hora.
RUN apt-get update \
    && apt-get install --yes --no-install-recommends ffmpeg fonts-montserrat fonts-inter \
    && rm -rf /var/lib/apt/lists/*
RUN uv sync --frozen --all-packages --no-install-workspace
COPY packages/ai packages/ai
COPY packages/core packages/core
COPY packages/storage packages/storage
COPY packages/transcription packages/transcription
COPY packages/video packages/video
COPY packages/youtube packages/youtube
COPY assets/brand assets/brand
COPY apps/api apps/api
COPY apps/worker apps/worker
COPY tests tests
RUN uv sync --frozen --all-packages
# As ferramentas de teste gravam os próprios caches em /app.
RUN chown clipforge:clipforge /app
USER clipforge
CMD ["pytest"]
