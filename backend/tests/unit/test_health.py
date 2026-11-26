from fastapi.testclient import TestClient

from app.main import app


def test_health_endpoint_when_called_returns_ok() -> None:
    assert TestClient(app).get("/health").json() == {"status": "ok"}
