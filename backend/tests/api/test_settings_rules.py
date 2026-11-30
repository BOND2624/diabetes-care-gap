"""Settings are whitelisted, validated, saved together and enforced by the call gates."""

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.access.models import AuditEvent
from tests.conftest import API

Headers = dict[str, str]


def test_unknown_setting_is_rejected(client: TestClient, admin_headers: Headers) -> None:
    response = client.put(
        f"{API}/settings", json={"values": {"colour": "x"}}, headers=admin_headers
    )
    assert response.status_code == 404
    assert response.json()["error"] == "unknown_setting"


def test_out_of_range_number_is_rejected(client: TestClient, admin_headers: Headers) -> None:
    for value in ("0", "11", "-1", "three"):
        response = client.put(
            f"{API}/settings", json={"values": {"max_attempts": value}}, headers=admin_headers
        )
        assert response.status_code == 422, value


def test_bad_time_and_reversed_window_are_rejected(
    client: TestClient, admin_headers: Headers
) -> None:
    bad = client.put(
        f"{API}/settings", json={"values": {"calling_window_end": "25:00"}}, headers=admin_headers
    )
    assert bad.status_code == 422
    reversed_window = client.put(
        f"{API}/settings", json={"values": {"calling_window_end": "07:00"}}, headers=admin_headers
    )
    assert reversed_window.json()["error"] == "invalid_calling_window"


def test_bulk_update_moves_the_whole_window_at_once(
    client: TestClient, admin_headers: Headers
) -> None:
    # 08:00-21:00 to 22:00-23:00 fails key by key in either order, but works as one update.
    response = client.put(
        f"{API}/settings",
        json={"values": {"calling_window_start": "22:00", "calling_window_end": "23:00"}},
        headers=admin_headers,
    )
    assert response.status_code == 200
    saved = {row["setting_key"]: row["setting_value"] for row in response.json()}
    assert saved["calling_window_start"] == "22:00"
    assert saved["calling_window_end"] == "23:00"
    assert saved["retry_spacing_hours"] == "24"


def test_bulk_update_saves_nothing_when_one_value_is_bad(
    client: TestClient, admin_headers: Headers
) -> None:
    response = client.put(
        f"{API}/settings",
        json={"values": {"daily_call_limit": "50", "max_attempts": "99"}},
        headers=admin_headers,
    )
    assert response.status_code == 422
    current = client.get(f"{API}/settings", headers=admin_headers).json()
    assert {row["setting_key"]: row["setting_value"] for row in current}[
        "daily_call_limit"
    ] == "100"


def test_change_is_audited_with_old_and_new_value(
    client: TestClient, db: Session, admin_headers: Headers
) -> None:
    client.put(f"{API}/settings", json={"values": {"max_attempts": "5"}}, headers=admin_headers)
    event = db.scalars(select(AuditEvent).where(AuditEvent.action_type == "setting.update")).one()
    assert event.change_description == "max_attempts: 3 -> 5"


def test_health_reports_database_and_mock_services(
    client: TestClient, admin_headers: Headers
) -> None:
    health = client.get(f"{API}/settings/health", headers=admin_headers).json()
    assert health[0] == {"service": "Database", "status": "healthy"}
    assert health[1]["service"] == "Chat agent (Azure OpenAI chat model)"
    assert health[2]["service"] == "Browser call voice agent (Azure OpenAI realtime)"
    assert {health[1]["status"], health[2]["status"]} <= {"configured", "not_configured"}
