import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.outreach.enums import AppRole
from tests.conftest import API, TEST_PASSWORD, add_user, auth_header


def test_login_valid_password_returns_token(client: TestClient, db: Session) -> None:
    user = add_user(db, AppRole.STAFF)
    response = client.post(
        f"{API}/auth/login", json={"email": user.email, "password": TEST_PASSWORD}
    )
    assert response.status_code == 200
    assert response.json()["role"] == "staff"


def test_login_wrong_password_rejected_with_error_shape(client: TestClient, db: Session) -> None:
    user = add_user(db, AppRole.STAFF)
    response = client.post(f"{API}/auth/login", json={"email": user.email, "password": "wrong"})
    assert response.status_code == 401
    assert response.json() == {
        "error": "invalid_credentials",
        "message": "Email or password is incorrect, or the account is locked. Try again later.",
    }


def test_login_disabled_user_rejected(client: TestClient, db: Session) -> None:
    user = add_user(db, AppRole.STAFF)
    user.is_active = False
    db.commit()
    response = client.post(
        f"{API}/auth/login", json={"email": user.email, "password": TEST_PASSWORD}
    )
    assert response.status_code == 401


def test_disabled_user_token_stops_working(client: TestClient, db: Session) -> None:
    user = add_user(db, AppRole.STAFF)
    headers = auth_header(user)
    user.is_active = False
    db.commit()
    assert client.get(f"{API}/auth/me", headers=headers).status_code == 401


def test_an_active_session_is_renewed_with_a_fresh_token(client: TestClient, db: Session) -> None:
    user = add_user(db, AppRole.STAFF)
    response = client.post(f"{API}/auth/refresh", headers=auth_header(user))
    assert response.status_code == 200
    fresh = {"Authorization": f"Bearer {response.json()['access_token']}"}
    assert client.get(f"{API}/auth/me", headers=fresh).json()["user_id"] == user.user_id


def test_renewal_needs_a_valid_session(client: TestClient, db: Session) -> None:
    from datetime import timedelta

    import jwt

    from app.core.config import get_settings
    from app.core.database import utc_now

    assert client.post(f"{API}/auth/refresh").status_code == 401  # not signed in

    user = add_user(db, AppRole.STAFF)
    expired = jwt.encode(
        {"sub": user.user_id, "role": "staff", "exp": utc_now() - timedelta(minutes=1)},
        get_settings().token_secret,
        algorithm="HS256",
    )
    response = client.post(f"{API}/auth/refresh", headers={"Authorization": f"Bearer {expired}"})
    assert response.status_code == 401  # an expired session cannot be brought back

    headers = auth_header(user)
    user.is_active = False
    db.commit()
    assert client.post(f"{API}/auth/refresh", headers=headers).status_code == 401  # disabled


def test_must_change_password_blocks_other_endpoints_until_changed(
    client: TestClient, db: Session
) -> None:
    headers = auth_header(add_user(db, AppRole.ADMIN, must_change_password=True))
    assert client.get(f"{API}/campaigns", headers=headers).json()["error"] == (
        "password_change_required"
    )
    assert client.get(f"{API}/auth/me", headers=headers).status_code == 200

    changed = client.post(
        f"{API}/auth/change-password",
        json={"current_password": TEST_PASSWORD, "new_password": "a-brand-new-password"},
        headers=headers,
    )
    assert changed.status_code == 204
    assert client.get(f"{API}/campaigns", headers=headers).status_code == 200


@pytest.mark.parametrize(
    "role,expected_screens",
    [
        (AppRole.ADMIN, ["users", "patients", "campaigns", "conversations"]),
        (AppRole.STAFF_COORDINATOR, ["patients", "campaigns", "conversations"]),
        (AppRole.CAMPAIGN_COORDINATOR, ["patients", "campaigns", "conversations"]),
        (AppRole.STAFF, ["patients", "campaigns", "conversations"]),
    ],
)
def test_login_returns_the_screens_for_the_role(
    client: TestClient, db: Session, role: AppRole, expected_screens: list[str]
) -> None:
    user = add_user(db, role)
    response = client.post(
        f"{API}/auth/login", json={"email": user.email, "password": TEST_PASSWORD}
    )
    body = response.json()
    assert body["role"] == role.value
    assert body["user_id"] == user.user_id
    assert body["full_name"] == user.full_name
    assert body["screens"] == expected_screens


def test_me_returns_screens_so_a_page_refresh_keeps_them(client: TestClient, db: Session) -> None:
    headers = auth_header(add_user(db, AppRole.ADMIN))
    assert client.get(f"{API}/auth/me", headers=headers).json()["screens"][0] == "users"
