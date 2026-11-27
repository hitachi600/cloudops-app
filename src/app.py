"""CloudOps Sample Flask API with Health Checks, Structured Logging, and Prometheus Metrics."""

from datetime import datetime, timezone
import json
import logging
import os
import time
from typing import Any

from flask import Flask, Response, g, jsonify, request
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)


def configure_logging(level: str = "INFO") -> logging.Logger:
    """Configure structured JSON logging to stdout for containers and CloudWatch."""
    logger = logging.getLogger("cloudops")
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))

    # Avoid duplicate log lines if create_app() is called multiple times in tests.
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
    return logger


def _is_truthy(value: str | None, default: bool = True) -> bool:
    """Parse boolean-like environment variable strings safely."""
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def create_app(test_config: dict[str, Any] | None = None) -> Flask:
    """Application factory that builds and configures the Flask app.

    Using a factory function makes unit testing isolated and clean because each
    test can pass its own configuration and Prometheus CollectorRegistry.
    """
    app = Flask(__name__)

    app.config["APP_NAME"] = os.getenv("APP_NAME", "cloudops-api")
    app.config["APP_VERSION"] = os.getenv("APP_VERSION", "0.1.0")
    app.config["ENVIRONMENT"] = os.getenv("ENVIRONMENT", "local")
    app.config["APP_HEALTHY"] = _is_truthy(os.getenv("APP_HEALTHY"), default=True)
    app.config["LOG_LEVEL"] = os.getenv("LOG_LEVEL", "INFO")

    if test_config:
        app.config.update(test_config)

    logger = configure_logging(app.config["LOG_LEVEL"])

    # Create a dedicated Prometheus registry per app instance so multiple app
    # instances created during tests do not collide on global metric names.
    registry = CollectorRegistry()

    request_counter = Counter(
        "http_requests_total",
        "Total number of HTTP requests handled by the CloudOps API",
        ["method", "endpoint", "status"],
        registry=registry,
    )
    request_latency = Histogram(
        "http_request_duration_seconds",
        "HTTP request latency in seconds",
        ["method", "endpoint"],
        registry=registry,
    )
    app_up_gauge = Gauge(
        "cloudops_app_up",
        "1 if the application reports healthy, 0 otherwise",
        registry=registry,
    )
    app_up_gauge.set(1 if app.config["APP_HEALTHY"] else 0)

    @app.before_request
    def start_timer() -> None:
        """Record request start time for latency measurement."""
        g.request_start_time = time.perf_counter()

    @app.after_request
    def record_metrics_and_log(response: Response) -> Response:
        """Record Prometheus metrics and emit a structured JSON access log."""
        endpoint = request.url_rule.rule if request.url_rule else "unknown"

        # Exclude /metrics scraping from inflating business endpoint counters if desired,
        # or track all routes consistently; here we track all non-/metrics routes cleanly.
        if endpoint != "/metrics":
            elapsed = time.perf_counter() - getattr(g, "request_start_time", time.perf_counter())
            request_counter.labels(
                method=request.method,
                endpoint=endpoint,
                status=str(response.status_code),
            ).inc()
            request_latency.labels(method=request.method, endpoint=endpoint).observe(elapsed)

            log_record = {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "level": "INFO",
                "service": app.config["APP_NAME"],
                "environment": app.config["ENVIRONMENT"],
                "method": request.method,
                "path": request.path,
                "status": response.status_code,
                "duration_ms": round(elapsed * 1000, 2),
            }
            logger.info(json.dumps(log_record))

        return response

    @app.get("/")
    def index() -> tuple[Response, int]:
        """Homepage / service status endpoint."""
        return (
            jsonify(
                {
                    "service": app.config["APP_NAME"],
                    "version": app.config["APP_VERSION"],
                    "environment": app.config["ENVIRONMENT"],
                    "status": "running",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "endpoints": ["/", "/health", "/ready", "/metrics"],
                }
            ),
            200,
        )

    @app.get("/health")
    def health() -> tuple[Response, int]:
        """Liveness health check endpoint used by Docker and Kubernetes."""
        healthy = bool(app.config["APP_HEALTHY"])
        app_up_gauge.set(1 if healthy else 0)

        if not healthy:
            return (
                jsonify(
                    {
                        "status": "unhealthy",
                        "service": app.config["APP_NAME"],
                        "version": app.config["APP_VERSION"],
                        "reason": "APP_HEALTHY is set to false",
                    }
                ),
                503,
            )

        return (
            jsonify(
                {
                    "status": "healthy",
                    "service": app.config["APP_NAME"],
                    "version": app.config["APP_VERSION"],
                }
            ),
            200,
        )

    @app.get("/ready")
    def ready() -> tuple[Response, int]:
        """Readiness check endpoint used by Kubernetes before routing traffic."""
        if not bool(app.config["APP_HEALTHY"]):
            return jsonify({"status": "not_ready"}), 503
        return jsonify({"status": "ready"}), 200

    @app.get("/metrics")
    def metrics() -> Response:
        """Expose Prometheus metrics in the standard text exposition format."""
        return Response(generate_latest(registry), mimetype=CONTENT_TYPE_LATEST)

    @app.errorhandler(404)
    def not_found(_error: Exception) -> tuple[Response, int]:
        """Return a clean JSON response instead of an HTML error page."""
        return jsonify({"error": "not_found", "path": request.path}), 404

    @app.errorhandler(500)
    def internal_error(_error: Exception) -> tuple[Response, int]:
        """Return a safe JSON error without leaking stack traces."""
        return jsonify({"error": "internal_server_error"}), 500

    return app


# Module-level app object used by Gunicorn in production containers (src.app:app).
app = create_app()

if __name__ == "__main__":
    # Development server only; containers use Gunicorn.
    port = int(os.getenv("PORT", "5000"))
    host = os.getenv("HOST", "127.0.0.1")
    app.run(host=host, port=port, debug=False)
