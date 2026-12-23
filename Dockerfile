# Python 3.12 and uv on a slim Debian base.
FROM ghcr.io/astral-sh/uv:python3.12-trixie-slim

WORKDIR /app

# Manage both Gunicorn servers within the container.
RUN apt-get update \
    && apt-get install -y --no-install-recommends supervisor \
    && rm -rf /var/lib/apt/lists/*

# Install the application and its locked production dependencies.
COPY . /app
RUN uv sync --locked --no-dev

ENV DB_URI=/data/reports.db \
    BLOB_URI=/data/blobs \
    DASH_CACHE_DIR=/data/dash-cache \
    DASH_DEBUG=false \
    LOG_LEVEL=INFO \
    WEB_CONCURRENCY=9 \
    ENABLE_ERROR_DASHBOARD=true

EXPOSE 8000 8001

# Prepare shared storage before starting both Gunicorn servers.
ENTRYPOINT ["/bin/sh", "/app/deploy/start.sh"]
CMD ["/usr/bin/supervisord", "-c", "/app/deploy/supervisord.conf"]
