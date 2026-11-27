"""Unit tests verifying API routes, health checks, error handling, and Prometheus metrics."""

import pytest

from src.app import create_app


@pytest.fixture()
def client():
    """Create a Flask test client backed by a fresh healthy app instance."""
    app = create_app(
        {
            "TESTING": True,
            "APP_NAME": "cloudops-api",
            "APP_VERSION": "0.1.0-test",
            "ENVIRONMENT": "test",
            "APP_HEALTHY": True,
        }
    )
    return app.test_client()


def test_index_returns_service_status(client):
    """GET / should return 200 JSON with expected service metadata for API clients."""
    response = client.get("/")
    assert response.status_code == 200

    payload = response.get_json()
    assert payload["service"] == "cloudops-api"
    assert payload["version"] == "0.1.0-test"
    assert payload["environment"] == "test"
    assert payload["status"] == "running"
    assert "/health" in payload["endpoints"]
    assert "/api/status" in payload["endpoints"]
    assert "/metrics" in payload["endpoints"]


def test_index_returns_html_ui_for_browser(client):
    """GET / should return an HTML status UI when requested by a browser."""
    response = client.get("/", headers={"Accept": "text/html,application/xhtml+xml"})
    assert response.status_code == 200
    assert "text/html" in response.content_type
    body = response.get_data(as_text=True)
    assert "CloudOps GitOps Platform" in body
    assert "/api/status" in body


def test_api_status_returns_json(client):
    """GET /api/status should always return JSON service metadata."""
    response = client.get("/api/status", headers={"Accept": "text/html"})
    assert response.status_code == 200
    assert response.get_json()["service"] == "cloudops-api"


def test_health_endpoint_healthy(client):
    """GET /health should return 200 when application is healthy."""
    response = client.get("/health")
    assert response.status_code == 200

    payload = response.get_json()
    assert payload["status"] == "healthy"
    assert payload["version"] == "0.1.0-test"


def test_health_and_ready_endpoints_unhealthy():
    """GET /health and /ready should return 503 when APP_HEALTHY is False."""
    app = create_app({"TESTING": True, "APP_HEALTHY": False})
    unhealthy_client = app.test_client()

    health_resp = unhealthy_client.get("/health")
    assert health_resp.status_code == 503
    assert health_resp.get_json()["status"] == "unhealthy"

    ready_resp = unhealthy_client.get("/ready")
    assert ready_resp.status_code == 503
    assert ready_resp.get_json()["status"] == "not_ready"


def test_ready_endpoint_healthy(client):
    """GET /ready should return 200 when application is ready."""
    response = client.get("/ready")
    assert response.status_code == 200
    assert response.get_json()["status"] == "ready"


def test_metrics_endpoint_exposes_prometheus_metrics(client):
    """GET /metrics should expose request, error, latency, uptime, and version metrics."""
    client.get("/")
    client.get("/health")
    client.get("/missing-route")

    response = client.get("/metrics")
    assert response.status_code == 200
    body = response.get_data(as_text=True)

    assert "http_requests_total" in body
    assert 'endpoint="/"' in body
    assert 'endpoint="/health"' in body
    assert "cloudops_http_errors_total" in body
    assert 'status="404"' in body
    assert "http_request_duration_seconds" in body
    assert "cloudops_app_up 1.0" in body
    assert "cloudops_app_uptime_seconds" in body
    assert 'cloudops_app_info{environment="test",service="cloudops-api",version="0.1.0-test"} 1.0' in body


def test_unknown_route_returns_json_404(client):
    """Unknown routes should return clean JSON 404 responses."""
    response = client.get("/does-not-exist")
    assert response.status_code == 404
    assert response.get_json()["error"] == "not_found"
