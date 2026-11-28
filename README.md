# CloudOps Application (`cloudops-app`)

A lightweight, production-structured Python **Flask API** designed for the **CloudOps GitOps Platform**.

## Endpoints

| Endpoint | Method | Purpose |
| :--- | :--- | :--- |
| `/` | `GET` | Browser status dashboard (`Accept: text/html`) or JSON status for API clients |
| `/api/status` | `GET` | Explicit JSON service status, version, and environment |
| `/health` | `GET` | Liveness check (`200` when healthy, `503` when `APP_HEALTHY=false`) |
| `/ready` | `GET` | Readiness check (`200` when ready, `503` otherwise) |
| `/metrics` | `GET` | Prometheus metrics (`http_requests_total`, `cloudops_http_errors_total`, `http_request_duration_seconds`, `cloudops_app_up`, `cloudops_app_uptime_seconds`, `cloudops_app_info`, `process_*`) |

## Local Development Setup

```bash
# 1. Create and activate a virtual environment
python3 -m venv .venv
source .venv/bin/activate   # On Windows PowerShell: .venv\Scripts\Activate.ps1

# 2. Install runtime and test dependencies
pip install -r requirements-dev.txt

# 3. Run unit tests
pytest -v

# 4. Start the API locally
python -m src.app
```

Test endpoints in another terminal:
```bash
curl http://127.0.0.1:5000/
curl http://127.0.0.1:5000/health
curl http://127.0.0.1:5000/metrics
```

## Git Branching & Pull Request Workflow

1. Never commit directly to `main` for new features.
2. Create a feature branch: `git checkout -b feature/<short-name>`.
3. Run tests (`pytest -v`) and secret scans (`gitleaks detect`) before committing.
4. Push the branch and open a Pull Request against `main`.
