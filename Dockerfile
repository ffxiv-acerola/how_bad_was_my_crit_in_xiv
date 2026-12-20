# Python 3.12 and uv on a slim Debian base.
FROM ghcr.io/astral-sh/uv:python3.12-trixie-slim

WORKDIR /app

# Install the application and its locked production dependencies.
COPY . /app
RUN uv sync --locked --no-dev

# Document the public app and private dashboard ports.
EXPOSE 8000 8001

# Check storage before starting the public app; Compose can override the command.
ENTRYPOINT ["/bin/sh", "/app/deploy/start.sh"]
CMD ["/app/.venv/bin/gunicorn", "-w", "5", "-b", "0.0.0.0:8000", "crit_app.app:server"]
