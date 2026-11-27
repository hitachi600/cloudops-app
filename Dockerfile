# ==============================================================================
# CloudOps API - Secure Production Dockerfile
# Base image: python:3.12-slim (small Debian-based official Python image)
# ==============================================================================
FROM python:3.12-slim

# Prevent Python from writing .pyc files and ensure stdout/stderr logs flush immediately
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_NAME="cloudops-api" \
    APP_VERSION="0.1.0" \
    ENVIRONMENT="container" \
    PORT="8080"

WORKDIR /app

# Apply OS security patches (e.g. libzstd1) without leaving apt caches behind
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*

# Create a dedicated non-root user and group (UID/GID 10001)
RUN groupadd --gid 10001 appgroup \
    && useradd --uid 10001 --gid appgroup --shell /usr/sbin/nologin --create-home appuser

# Install runtime Python dependencies, then remove pip/setuptools/ensurepip
# so the production container has no package manager and zero stale SBOMs.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && python -m pip uninstall -y pip setuptools \
    && rm -rf /usr/local/lib/python3.12/ensurepip

# Copy only application source code (tests and .venv are excluded by .dockerignore)
COPY --chown=10001:10001 src/ ./src/

# Switch to non-root user before starting the application
USER 10001:10001

# Unprivileged port > 1024 works cleanly as non-root
EXPOSE 8080

# Built-in container health check using Python standard library (no curl needed)
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=2)" || exit 1

# Run with 1 threaded Gunicorn worker per Pod so Prometheus in-memory counters stay consistent across scrapes
CMD ["gunicorn", "--bind", "0.0.0.0:8080", "--workers", "1", "--threads", "4", "--access-logfile", "-", "--error-logfile", "-", "src.app:app"]
