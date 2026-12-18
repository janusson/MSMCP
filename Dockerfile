FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim@sha256:531f855bda2c73cd6ef67d56b733b357cea384185b3022bd09f05e002cd144ca

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Keep dependency resolution reproducible from the committed lockfile.
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --frozen --no-dev \
    && groupadd --system --gid 10001 msmcp \
    && useradd --system --uid 10001 --gid 10001 --home-dir /nonexistent --shell /usr/sbin/nologin msmcp \
    && chmod -R a-w /app \
    && mkdir -p /data \
    && chmod 0555 /data

# Runtime hardening: no resolver/cache writes, run as a non-root identity, and
# execute the installed entry point directly instead of through `uv run`.
ENV UV_NO_SYNC=1 \
    UV_NO_CACHE=1 \
    MSMCP_ALLOWED_ROOT=/data
USER 10001:10001
WORKDIR /data

# MSMCP is a local MCP server: JSON-RPC uses stdio, not a listening port.
ENTRYPOINT ["/app/.venv/bin/msmcp"]
