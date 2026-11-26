"""App-managed sign-in: email and password checked against app_users."""

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.access.audit import log_audit
from app.access.identity import Principal
from app.access.models import AppUser
from app.access.permissions import effective_permissions
from app.core.config import get_settings
from app.core.database import as_utc, utc_now
from app.core.errors import ApiError
from app.core.security import create_token, decode_token, verify_password


def _sign_in_failed() -> ApiError:
    # One message for every failure, so sign-in does not reveal which emails exist.
    return ApiError(
        401,
        "invalid_credentials",
        "Email or password is incorrect, or the account is locked. Try again later.",
    )


def _is_locked(user: AppUser) -> bool:
    return user.locked_until is not None and as_utc(user.locked_until) > utc_now()


def _temporary_password_expired(user: AppUser) -> bool:
    expires_at = user.temporary_password_expires_at
    return expires_at is not None and as_utc(expires_at) <= utc_now()


class AppIdentityProvider:
    def __init__(self, db: Session) -> None:
        self._db = db

    def authenticate(self, email: str, password: str) -> str:
        user = self._db.scalar(select(AppUser).where(AppUser.email == email.lower()))
        if user is None or _is_locked(user):
            raise _sign_in_failed()
        if not verify_password(password, user.password_hash):
            self._record_failed_sign_in(user)
            raise _sign_in_failed()
        if not user.is_active:
            raise _sign_in_failed()
        # Only someone who knows the password reaches this, so it reveals nothing.
        if _temporary_password_expired(user):
            raise ApiError(
                401, "temporary_password_expired", "Ask an Admin for a new temporary password"
            )
        user.failed_login_count = 0
        user.locked_until = None
        log_audit(self._db, user.user_id, "user.sign_in", "app_user", user.user_id)
        return create_token(user.user_id, user.role.value)

    def _record_failed_sign_in(self, user: AppUser) -> None:
        settings = get_settings()
        user.failed_login_count += 1
        description = f"Failed attempt {user.failed_login_count}"
        log_audit(self._db, None, "user.sign_in_failed", "app_user", user.user_id, description)
        if user.failed_login_count >= settings.max_failed_logins:
            user.failed_login_count = 0
            user.locked_until = utc_now() + timedelta(minutes=settings.login_lockout_minutes)
            log_audit(self._db, None, "user.lock", "app_user", user.user_id)
        # Committed here because the error raised next rolls the request back.
        self._db.commit()

    def verify(self, token: str) -> Principal:
        claims = decode_token(token)
        user = self._db.get(AppUser, claims["sub"])
        if user is None or not user.is_active:
            raise ApiError(401, "invalid_token", "Sign in again")
        # Read on every request, so a permission change applies at the user's next click.
        permissions = effective_permissions(user.role, user.permissions)
        return Principal(user_id=user.user_id, role=user.role, permissions=permissions)
