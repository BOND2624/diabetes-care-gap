"""Staff accounts. Accounts are disabled, never deleted."""

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.access.audit import log_audit
from app.access.models import AppUser
from app.access.permissions import KEYS, effective_permissions, serialize
from app.core.config import get_settings
from app.core.database import stamp, utc_now
from app.core.errors import ApiError, not_found
from app.core.security import generate_temporary_password, hash_password, verify_password
from app.outreach.enums import AppRole


def get_user(db: Session, user_id: str) -> AppUser:
    user = db.get(AppUser, user_id)
    if user is None:
        raise not_found("User")
    return user


def _issue_temporary_password(user: AppUser) -> str:
    """Only the hash is kept, so the returned value can be shown once and never again."""
    password = generate_temporary_password()
    valid_for = timedelta(hours=get_settings().temporary_password_valid_hours)
    user.password_hash = hash_password(password)
    user.must_change_password = True
    user.temporary_password_expires_at = utc_now() + valid_for
    user.failed_login_count = 0
    user.locked_until = None
    return password


def create_user(
    db: Session, actor_id: str | None, email: str, full_name: str, role: AppRole
) -> tuple[AppUser, str]:
    """Returns the user and their temporary password."""
    email = email.lower()
    if db.scalar(select(AppUser).where(AppUser.email == email)) is not None:
        raise ApiError(409, "email_in_use", "A user with this email already exists")
    user = AppUser(email=email, full_name=full_name, role=role)
    password = _issue_temporary_password(user)
    stamp(user, actor_id)
    db.add(user)
    db.flush()
    log_audit(db, actor_id, "user.create", "app_user", user.user_id, f"Role {role.value}")
    return user, password


def update_user(
    db: Session,
    actor_id: str,
    user_id: str,
    full_name: str | None,
    role: AppRole | None,
    is_active: bool | None,
) -> AppUser:
    user = get_user(db, user_id)
    if actor_id == user_id and (is_active is False or role not in (None, AppRole.ADMIN)):
        raise ApiError(409, "cannot_change_own_access", "Ask another Admin to do this")
    if full_name is not None:
        user.full_name = full_name
    if role is not None:
        if role is not user.role:
            user.permissions = None  # a new role starts from that role's defaults
        user.role = role
    if is_active is not None:
        user.is_active = is_active
    stamp(user, actor_id)
    log_audit(db, actor_id, "user.update", "app_user", user.user_id)
    return user


def set_permissions(
    db: Session, actor_id: str, user_id: str, permissions: list[str] | None
) -> AppUser:
    """Grants exactly `permissions` to one non-Admin user; None means their role's defaults."""
    user = get_user(db, user_id)
    if user.role is AppRole.ADMIN:
        raise ApiError(409, "admin_has_all", "Admins always have every permission")
    if permissions is not None:
        unknown = sorted(set(permissions) - KEYS)
        if unknown:
            raise ApiError(422, "unknown_permission", f"Unknown permission: {', '.join(unknown)}")
    before = sorted(effective_permissions(user.role, user.permissions))
    user.permissions = serialize(permissions)
    stamp(user, actor_id)
    after = sorted(effective_permissions(user.role, user.permissions))
    added = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    log_audit(
        db,
        actor_id,
        "user.permissions",
        "app_user",
        user.user_id,
        "Role defaults" if permissions is None else f"+{added} -{removed}",
    )
    return user


def reset_password(db: Session, actor_id: str | None, user_id: str) -> tuple[AppUser, str]:
    """Returns the user and their new temporary password. Also clears any lockout."""
    user = get_user(db, user_id)
    password = _issue_temporary_password(user)
    stamp(user, actor_id)
    log_audit(db, actor_id, "user.reset_password", "app_user", user.user_id)
    return user, password


def change_own_password(
    db: Session, user_id: str, current_password: str, new_password: str
) -> None:
    user = get_user(db, user_id)
    if not verify_password(current_password, user.password_hash):
        raise ApiError(400, "invalid_credentials", "Current password is incorrect")
    if current_password == new_password:
        raise ApiError(400, "password_unchanged", "Choose a different password")
    user.password_hash = hash_password(new_password)
    user.must_change_password = False
    user.temporary_password_expires_at = None
    stamp(user, user_id)
    log_audit(db, user_id, "user.change_password", "app_user", user.user_id)
