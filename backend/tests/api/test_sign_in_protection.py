"""Generated temporary passwords, their expiry, and login lockout."""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.access.models import AppUser, AuditEvent
from app.core.config import get_settings
from app.core.database import utc_now
from app.core.security import verify_password
from app.outreach.enums import AppRole
from app.outreach.seed import reset_first_admin_password, seed_first_admin
from tests.conftest import API, TEST_PASSWORD, add_user, auth_header

WRONG_PASSWORD = "not-the-password"
NEW_PASSWORD = "a-brand-new-password"


def invite(client: TestClient, admin_headers: dict[str, str], email: str) -> dict[str, str]:
    body = {"email": email, "username": "Person", "role": "staff"}
    response = client.post(f"{API}/users/invite", json=body, headers=admin_headers)
    assert response.status_code == 201
    return response.json()


def sign_in(client: TestClient, email: str, password: str) -> int:
    response = client.post(f"{API}/auth/login", json={"email": email, "password": password})
    return response.status_code


def fail_until_locked(client: TestClient, email: str) -> None:
    for _ in range(get_settings().max_failed_logins):
        assert sign_in(client, email, WRONG_PASSWORD) == 401


def test_invite_two_users_generates_different_passwords(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    first = invite(client, admin_headers, "first@example.com")
    second = invite(client, admin_headers, "second@example.com")
    assert first["temporary_password"] != second["temporary_password"]


def test_invite_with_a_chosen_password_ignores_it(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    body = {
        "email": "chosen@example.com",
        "username": "Person",
        "role": "staff",
        "password": "chosen-by-the-admin",
    }
    client.post(f"{API}/users/invite", json=body, headers=admin_headers)
    user = db.scalar(select(AppUser).where(AppUser.email == "chosen@example.com"))
    assert not verify_password("chosen-by-the-admin", user.password_hash)


def test_invite_stores_only_the_hash_and_audits_no_password(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    password = invite(client, admin_headers, "hash@example.com")["temporary_password"]
    user = db.scalar(select(AppUser).where(AppUser.email == "hash@example.com"))
    assert user.password_hash != password
    assert verify_password(password, user.password_hash)
    descriptions = db.scalars(select(AuditEvent.change_description)).all()
    assert not any(password in description for description in descriptions)


def test_user_list_never_returns_a_temporary_password(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    password = invite(client, admin_headers, "list@example.com")["temporary_password"]
    response = client.get(f"{API}/users", headers=admin_headers)
    assert password not in response.text


def test_login_expired_temporary_password_rejected(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    password = invite(client, admin_headers, "late@example.com")["temporary_password"]
    user = db.scalar(select(AppUser).where(AppUser.email == "late@example.com"))
    user.temporary_password_expires_at = utc_now() - timedelta(minutes=1)
    db.commit()

    response = client.post(
        f"{API}/auth/login", json={"email": "late@example.com", "password": password}
    )
    assert response.status_code == 401
    assert response.json()["error"] == "temporary_password_expired"


def test_login_expired_with_wrong_password_reveals_nothing_about_expiry(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    invite(client, admin_headers, "late@example.com")
    user = db.scalar(select(AppUser).where(AppUser.email == "late@example.com"))
    user.temporary_password_expires_at = utc_now() - timedelta(minutes=1)
    db.commit()

    response = client.post(
        f"{API}/auth/login", json={"email": "late@example.com", "password": WRONG_PASSWORD}
    )
    assert response.json()["error"] == "invalid_credentials"


def test_change_password_removes_the_expiry(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    password = invite(client, admin_headers, "keeper@example.com")["temporary_password"]
    user = db.scalar(select(AppUser).where(AppUser.email == "keeper@example.com"))
    response = client.post(
        f"{API}/auth/change-password",
        json={"current_password": password, "new_password": NEW_PASSWORD},
        headers=auth_header(user),
    )
    assert response.status_code == 204
    assert user.temporary_password_expires_at is None


def test_reset_password_generates_a_working_temporary_password(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    user = add_user(db, AppRole.STAFF)
    response = client.post(f"{API}/users/{user.user_id}/reset-password", headers=admin_headers)
    assert response.status_code == 200
    password = response.json()["temporary_password"]
    assert sign_in(client, user.email, password) == 200
    assert sign_in(client, user.email, TEST_PASSWORD) == 401
    assert user.must_change_password is True


def test_login_correct_password_while_locked_rejected(client: TestClient, db: Session) -> None:
    user = add_user(db, AppRole.STAFF)
    fail_until_locked(client, user.email)
    assert sign_in(client, user.email, TEST_PASSWORD) == 401


def test_login_one_failure_short_of_the_limit_still_allows_sign_in(
    client: TestClient, db: Session
) -> None:
    user = add_user(db, AppRole.STAFF)
    for _ in range(get_settings().max_failed_logins - 1):
        sign_in(client, user.email, WRONG_PASSWORD)
    assert sign_in(client, user.email, TEST_PASSWORD) == 200


def test_login_success_clears_the_failure_count(client: TestClient, db: Session) -> None:
    user = add_user(db, AppRole.STAFF)
    sign_in(client, user.email, WRONG_PASSWORD)
    sign_in(client, user.email, TEST_PASSWORD)
    db.refresh(user)
    assert user.failed_login_count == 0


def test_login_after_lockout_time_passes_allowed(client: TestClient, db: Session) -> None:
    user = add_user(db, AppRole.STAFF)
    fail_until_locked(client, user.email)
    db.refresh(user)
    user.locked_until = utc_now() - timedelta(seconds=1)
    db.commit()
    assert sign_in(client, user.email, TEST_PASSWORD) == 200


def test_lockout_writes_an_audit_event(client: TestClient, db: Session) -> None:
    user = add_user(db, AppRole.STAFF)
    fail_until_locked(client, user.email)
    actions = list(
        db.scalars(select(AuditEvent.action_type).where(AuditEvent.resource_id == user.user_id))
    )
    assert "user.lock" in actions
    # Each failed attempt is audited too, so repeated guessing is visible on the Audit Log.
    assert actions.count("user.sign_in_failed") == get_settings().max_failed_logins


def test_locked_account_and_unknown_email_get_the_same_answer(
    client: TestClient, db: Session
) -> None:
    user = add_user(db, AppRole.STAFF)
    fail_until_locked(client, user.email)
    locked = client.post(f"{API}/auth/login", json={"email": user.email, "password": TEST_PASSWORD})
    unknown = client.post(
        f"{API}/auth/login", json={"email": "nobody@example.com", "password": TEST_PASSWORD}
    )
    assert locked.status_code == unknown.status_code
    assert locked.json() == unknown.json()


def test_admin_reset_clears_a_lockout(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    user = add_user(db, AppRole.STAFF)
    fail_until_locked(client, user.email)
    response = client.post(f"{API}/users/{user.user_id}/reset-password", headers=admin_headers)
    assert sign_in(client, user.email, response.json()["temporary_password"]) == 200


def test_seed_first_admin_generates_a_password_that_works(db: Session) -> None:
    password = seed_first_admin(db)
    admin = db.scalar(select(AppUser).where(AppUser.email == get_settings().seed_admin_email))
    assert verify_password(password, admin.password_hash)
    assert admin.must_change_password is True


def test_seed_first_admin_with_existing_users_changes_nothing(db: Session) -> None:
    add_user(db, AppRole.ADMIN)
    assert seed_first_admin(db) is None


def test_reset_first_admin_password_replaces_the_password_and_lockout(db: Session) -> None:
    first_password = seed_first_admin(db)
    admin = db.scalar(select(AppUser).where(AppUser.email == get_settings().seed_admin_email))
    admin.locked_until = utc_now() + timedelta(minutes=5)

    new_password = reset_first_admin_password(db)

    assert new_password != first_password
    assert verify_password(new_password, admin.password_hash)
    assert admin.locked_until is None


def test_reset_first_admin_password_without_that_user_stops(db: Session) -> None:
    with pytest.raises(SystemExit):
        reset_first_admin_password(db)
