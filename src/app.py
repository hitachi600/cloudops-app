"""CloudOps Sample Flask API with Health Checks, Structured Logging, and Prometheus Metrics."""

from datetime import datetime, timezone
import html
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
    ProcessCollector,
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
    ProcessCollector(registry=registry)
    app_start_time = time.monotonic()

    request_counter = Counter(
        "http_requests_total",
        "Total number of HTTP requests handled by the CloudOps API",
        ["method", "endpoint", "status"],
        registry=registry,
    )
    error_counter = Counter(
        "cloudops_http_errors_total",
        "Total number of HTTP 4xx and 5xx error responses",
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

    app_uptime_gauge = Gauge(
        "cloudops_app_uptime_seconds",
        "Seconds since this CloudOps application instance started",
        registry=registry,
    )
    app_info_gauge = Gauge(
        "cloudops_app_info",
        "Static application build and runtime metadata (value is always 1)",
        ["service", "version", "environment"],
        registry=registry,
    )
    app_info_gauge.labels(
        service=str(app.config["APP_NAME"]),
        version=str(app.config["APP_VERSION"]),
        environment=str(app.config["ENVIRONMENT"]),
    ).set(1)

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
            if response.status_code >= 400:
                error_counter.labels(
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

    def _status_payload() -> dict[str, Any]:
        return {
            "service": app.config["APP_NAME"],
            "version": app.config["APP_VERSION"],
            "environment": app.config["ENVIRONMENT"],
            "status": "running" if app.config["APP_HEALTHY"] else "degraded",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "endpoints": ["/", "/api/status", "/health", "/ready", "/metrics"],
        }

    @app.get("/")
    def index() -> Response | tuple[Response, int]:
        """Homepage: serves an interactive status UI to browsers and JSON to API clients."""
        accept_header = request.headers.get("Accept", "")
        if "text/html" in accept_header and request.accept_mimetypes.best_match(["text/html", "application/json"]) == "text/html":
            payload = _status_payload()
            svc_name = html.escape(str(payload["service"]))
            svc_ver = html.escape(str(payload["version"]))
            svc_env = html.escape(str(payload["environment"]))
            html_page = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>CloudOps Platform – Live Service Dashboard</title>
  <style>
    :root {{ --bg:#0b1220; --card:#121b2e; --border:#24324d; --text:#e6edf7; --muted:#9fb0cc; --green:#22c55e; --blue:#38bdf8; --red:#ef4444; }}
    * {{ box-sizing:border-box; font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; }}
    body {{ margin:0; background:var(--bg); color:var(--text); padding:28px; }}
    .wrap {{ max-width:960px; margin:0 auto; }}
    .hdr {{ display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px; margin-bottom:20px; }}
    .badge {{ padding:6px 12px; border-radius:999px; font-weight:600; font-size:13px; background:rgba(34,197,94,.15); color:var(--green); border:1px solid rgba(34,197,94,.4); }}
    .grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(200px,1fr)); gap:14px; margin-bottom:20px; }}
    .card {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:16px; }}
    .lbl {{ color:var(--muted); font-size:12px; text-transform:uppercase; letter-spacing:.05em; }}
    .val {{ font-size:20px; font-weight:700; margin-top:6px; }}
    .btns {{ display:flex; flex-wrap:wrap; gap:10px; margin-top:12px; }}
    a.btn, button.btn {{ background:#1b2842; color:var(--text); border:1px solid var(--border); padding:9px 14px; border-radius:8px; text-decoration:none; cursor:pointer; font-size:14px; }}
    a.btn:hover, button.btn:hover {{ border-color:var(--blue); color:var(--blue); }}
    pre {{ background:#070c16; border:1px solid var(--border); border-radius:10px; padding:14px; overflow:auto; max-height:280px; color:#b7f0c9; font-size:13px; }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="hdr">
      <div>
        <h1 style="margin:0;font-size:26px;">CloudOps GitOps Platform</h1>
        <p style="margin:4px 0 0;color:var(--muted);">Production-grade Kubernetes &amp; GitOps Delivery Demo</p>
      </div>
      <span class="badge" id="healthBadge">Checking health...</span>
    </div>
    <div class="grid">
      <div class="card"><div class="lbl">Service</div><div class="val">{svc_name}</div></div>
      <div class="card"><div class="lbl">Deployed Version</div><div class="val">{svc_ver}</div></div>
      <div class="card"><div class="lbl">Environment</div><div class="val">{svc_env}</div></div>
      <div class="card"><div class="lbl">Readiness Probe</div><div class="val" id="readyVal">Checking...</div></div>
    </div>
    <div class="card" style="margin-bottom:20px;">
      <div class="lbl">Interactive Endpoints &amp; Platform UIs</div>
      <div class="btns">
        <button class="btn" onclick="probe('/api/status')">Test /api/status (JSON)</button>
        <button class="btn" onclick="probe('/health')">Test /health</button>
        <button class="btn" onclick="probe('/ready')">Test /ready</button>
        <button class="btn" onclick="probe('/metrics')">Preview /metrics (Prometheus)</button>
        <a class="btn" href="http://127.0.0.1:30300" target="_blank">Open Grafana UI (:30300)</a>
      </div>
      <pre id="out">Click any endpoint button above to inspect live response...</pre>
    </div>
  </div>
  <script>
    async function probe(path) {{
      const res = await fetch(path);
      const txt = await res.text();
      document.getElementById('out').textContent = 'HTTP ' + res.status + ' ' + path + '\\n\\n' + txt;
    }}
    async function refreshStatus() {{
      try {{
        const h = await fetch('/health');
        const hb = document.getElementById('healthBadge');
        hb.textContent = h.ok ? 'HEALTHY (200 OK)' : 'UNHEALTHY (' + h.status + ')';
        if (!h.ok) {{ hb.style.color = 'var(--red)'; }}
        const r = await fetch('/ready');
        document.getElementById('readyVal').textContent = r.ok ? 'Ready (200)' : 'Not Ready (' + r.status + ')';
      }} catch (e) {{}}
    }}
    refreshStatus();
    probe('/api/status');
  </script>
</body>
</html>"""
            return Response(html_page, status=200, mimetype="text/html")

        return jsonify(_status_payload()), 200

    @app.get("/api/status")
    def api_status() -> tuple[Response, int]:
        """Explicit JSON status endpoint."""
        return jsonify(_status_payload()), 200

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
        app_uptime_gauge.set(round(time.monotonic() - app_start_time, 3))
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
