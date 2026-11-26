from fastapi import APIRouter
from sqlalchemy import func, select

from app.access import users
from app.access.models import AppUser
from app.access.permissions import CATALOG, ROLE_DEFAULTS, effective_permissions
from app.access.roles import ROLE_LABELS
from app.api.dependencies import AdminOnly, DbSession, Paging
from app.api.schemas.access import (
    InvitedUserOut,
    PermissionOption,
    RoleOption,
    TemporaryPasswordOut,
    UserInvite,
    UserOut,
    UserPermissionsOut,
    UserPermissionsUpdate,
    UserUpdate,
)
from app.api.schemas.common import Page
from app.outreach.enums import AppRole

router = APIRouter(prefix="/users", tags=["users"])


@router.get("")
def list_users(db: DbSession, _: AdminOnly, paging: Paging) -> Page[UserOut]:
    total = db.scalar(select(func.count()).select_from(AppUser)) or 0
    rows = db.scalars(
        select(AppUser)
        .order_by(AppUser.email)
        .offset((paging.page - 1) * paging.page_size)
        .limit(paging.page_size)
    )
    items = [UserOut.model_validate(row) for row in rows]
    return Page(items=items, total=total, page=paging.page, page_size=paging.page_size)


@router.get("/roles")
def list_roles(_: AdminOnly) -> list[RoleOption]:
    """The role dropdown on the invite screen."""
    return [RoleOption(value=role, label=label) for role, label in ROLE_LABELS.items()]


@router.post("/invite", status_code=201)
def invite_user(body: UserInvite, db: DbSession, admin: AdminOnly) -> InvitedUserOut:
    """Admin gives a new person access. The id and temporary password are generated here."""
    user, password = users.create_user(db, admin.user_id, body.email, body.username, body.role)
    return InvitedUserOut(
        user_id=user.user_id,
        email=user.email,
        username=user.full_name,
        role=user.role,
        must_change_password=user.must_change_password,
        temporary_password=password,
        temporary_password_expires_at=user.temporary_password_expires_at,
    )


@router.patch("/{user_id}")
def update_user(user_id: str, body: UserUpdate, db: DbSession, admin: AdminOnly) -> UserOut:
    user = users.update_user(db, admin.user_id, user_id, body.full_name, body.role, body.is_active)
    return UserOut.model_validate(user)


def _permissions_view(user: AppUser) -> UserPermissionsOut:
    return UserPermissionsOut(
        user_id=user.user_id,
        role=user.role,
        permissions=sorted(effective_permissions(user.role, user.permissions)),
        role_defaults=sorted(ROLE_DEFAULTS[user.role]),
        is_custom=user.permissions is not None,
        editable=user.role is not AppRole.ADMIN,
        catalog=[PermissionOption(key=p.key, group=p.group, label=p.label) for p in CATALOG],
    )


@router.get("/{user_id}/permissions")
def get_permissions(user_id: str, db: DbSession, _: AdminOnly) -> UserPermissionsOut:
    return _permissions_view(users.get_user(db, user_id))


@router.put("/{user_id}/permissions")
def set_permissions(
    user_id: str, body: UserPermissionsUpdate, db: DbSession, admin: AdminOnly
) -> UserPermissionsOut:
    """Saves the ticked permissions for one person; `null` returns them to their role's."""
    user = users.set_permissions(db, admin.user_id, user_id, body.permissions)
    return _permissions_view(user)


@router.post("/{user_id}/reset-password")
def reset_password(user_id: str, db: DbSession, admin: AdminOnly) -> TemporaryPasswordOut:
    user, password = users.reset_password(db, admin.user_id, user_id)
    return TemporaryPasswordOut(
        temporary_password=password,
        temporary_password_expires_at=user.temporary_password_expires_at,
    )
