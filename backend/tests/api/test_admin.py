import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.access.models import AppUser
from app.outreach.enums import AppRole
from tests.conftest import API

MINIMUM_PASSWORD_LENGTH = 10


def invite_body(role: AppRole) -> dict[str, str]:
    return {
        "email": "invited@example.com",
        "username": "New Person",
        "role": role.value,
    }


def test_create_user_forces_password_change_and_writes_audit(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    response = client.post(
        f"{API}/users/invite",
        json={
            "email": "New.Person@example.com",
            "username": "New Person",
            "role": "staff",
        },
        headers=admin_headers,
    )
    assert response.status_code == 201
    assert response.json()["must_change_password"] is True
    assert "password_hash" not in response.json()

    events = client.get(
        f"{API}/audit-events", params={"action": "user.create"}, headers=admin_headers
    )
    assert events.json()["total"] == 1


def test_disable_user_keeps_the_row(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    user = db.scalars(select(AppUser)).first()
    other = client.post(
        f"{API}/users/invite",
        json={
            "email": "other@example.com",
            "username": "Other",
            "role": "staff",
        },
        headers=admin_headers,
    ).json()
    response = client.patch(
        f"{API}/users/{other['user_id']}", json={"is_active": False}, headers=admin_headers
    )
    assert response.json()["is_active"] is False
    assert user is not None
    assert db.get(AppUser, other["user_id"]) is not None


def test_admin_cannot_disable_themselves(client: TestClient, admin_headers: dict[str, str]) -> None:
    me = client.get(f"{API}/auth/me", headers=admin_headers).json()
    response = client.patch(
        f"{API}/users/{me['user_id']}", json={"is_active": False}, headers=admin_headers
    )
    assert response.status_code == 409


def test_settings_defaults_then_update(client: TestClient, admin_headers: dict[str, str]) -> None:
    before = client.get(f"{API}/settings", headers=admin_headers).json()
    assert {"setting_key": "max_attempts", "setting_value": "3"} in before

    client.put(f"{API}/settings", json={"values": {"max_attempts": "5"}}, headers=admin_headers)
    after = client.get(f"{API}/settings", headers=admin_headers).json()
    assert {"setting_key": "max_attempts", "setting_value": "5"} in after


def test_audit_log_has_no_write_routes(client: TestClient, admin_headers: dict[str, str]) -> None:
    assert client.post(f"{API}/audit-events", headers=admin_headers).status_code == 405
    assert client.delete(f"{API}/audit-events", headers=admin_headers).status_code == 405


@pytest.mark.parametrize("role", list(AppRole))
def test_invite_user_with_any_role_generates_id_and_forces_password_change(
    client: TestClient, admin_headers: dict[str, str], role: AppRole
) -> None:
    response = client.post(f"{API}/users/invite", json=invite_body(role), headers=admin_headers)
    assert response.status_code == 201
    invited = response.json()
    assert invited["user_id"]
    assert invited["username"] == "New Person"
    assert invited["role"] == role.value
    assert invited["must_change_password"] is True
    assert len(invited["temporary_password"]) >= MINIMUM_PASSWORD_LENGTH
    assert "password_hash" not in invited


def test_invited_user_signs_in_with_the_invited_role(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    body = invite_body(AppRole.CAMPAIGN_COORDINATOR)
    invited = client.post(f"{API}/users/invite", json=body, headers=admin_headers).json()

    login = client.post(
        f"{API}/auth/login",
        json={"email": body["email"], "password": invited["temporary_password"]},
    )
    assert login.status_code == 200
    assert login.json()["role"] == "campaign_coordinator"
    assert login.json()["must_change_password"] is True


def test_invite_same_email_twice_rejected(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    body = invite_body(AppRole.STAFF)
    client.post(f"{API}/users/invite", json=body, headers=admin_headers)
    repeated = client.post(f"{API}/users/invite", json=body, headers=admin_headers)
    assert repeated.status_code == 409
    assert repeated.json()["error"] == "email_in_use"


def test_invite_unknown_role_rejected(client: TestClient, admin_headers: dict[str, str]) -> None:
    body = invite_body(AppRole.STAFF) | {"role": "superuser"}
    response = client.post(f"{API}/users/invite", json=body, headers=admin_headers)
    assert response.status_code == 422


def test_invite_writes_audit_event(client: TestClient, admin_headers: dict[str, str]) -> None:
    client.post(f"{API}/users/invite", json=invite_body(AppRole.STAFF), headers=admin_headers)
    events = client.get(
        f"{API}/audit-events", params={"action": "user.create"}, headers=admin_headers
    )
    assert events.json()["total"] == 1
