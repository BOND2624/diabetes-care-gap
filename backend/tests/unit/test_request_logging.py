"""Request log lines carry a correlation id and the route template, never patient ids."""

import logging

import pytest
from fastapi.testclient import TestClient

from tests.conftest import API

Headers = dict[str, str]


def test_log_line_uses_route_template_and_returns_request_id(
    client: TestClient, coordinator_headers: Headers, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="app.requests"):
        response = client.get(f"{API}/patients/MRN-123?search=Alex", headers=coordinator_headers)
    line = next(r.getMessage() for r in caplog.records if r.name == "app.requests")
    assert "/patients/{patient_id} status=404" in line
    assert "MRN-123" not in line and "Alex" not in line
    assert f"request_id={response.headers['X-Request-ID']}" in line


def test_caller_request_id_is_kept_only_when_safe(client: TestClient) -> None:
    kept = client.get("/health", headers={"X-Request-ID": "abc12345-from-client"})
    assert kept.headers["X-Request-ID"] == "abc12345-from-client"
    replaced = client.get("/health", headers={"X-Request-ID": "bad id\nwith newline"})
    assert replaced.headers["X-Request-ID"] != "bad id\nwith newline"
