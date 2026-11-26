"""Role enforcement. Every endpoint depends on one of these. Order: admin > coordinators > staff."""

from collections.abc import Callable

import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.access.app_identity import AppIdentityProvider
from app.access.identity import Principal
from app.access.models import AppUser
from app.core.database import DbDependency
from app.core.errors import ApiError
from app.outreach.enums import AppRole

ROLE_RANK = {
    AppRole.STAFF: 1,
    AppRole.STAFF_COORDINATOR: 2,
    AppRole.CAMPAIGN_COORDINATOR: 2,
    AppRole.ADMIN: 3,
}

ROLE_LABELS = {
    AppRole.ADMIN: "Admin",
    AppRole.STAFF_COORDINATOR: "Staff Coordinator",
    AppRole.CAMPAIGN_COORDINATOR: "Campaign Coordinator",
    AppRole.STAFF: "Staff",
}

WORK_SCREENS = ("patients", "campaigns", "conversations")

bearer_scheme = HTTPBearer(auto_error=False)


def has_role(principal: Principal, minimum_role: AppRole) -> bool:
    return ROLE_RANK[principal.role] >= ROLE_RANK[minimum_role]


def screens_for(role: AppRole) -> list[str]:
    """The screens a role opens after login; the first one is the landing screen."""
    if role is AppRole.ADMIN:
        return ["users", *WORK_SCREENS]
    return list(WORK_SCREENS)


def get_principal(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = DbDependency,
) -> Principal:
    """Who is calling. Used directly only by /auth/me and /auth/change-password."""
    if credentials is None:
        raise ApiError(401, "not_authenticated", "Sign in first")
    try:
        return AppIdentityProvider(db).verify(credentials.credentials)
    except jwt.InvalidTokenError as error:
        raise ApiError(401, "invalid_token", "Sign in again") from error


def require_role(minimum_role: AppRole) -> Callable[..., Principal]:
    def check(
        principal: Principal = Depends(get_principal), db: Session = DbDependency
    ) -> Principal:
        if not has_role(principal, minimum_role):
            raise ApiError(403, "forbidden", "Your role cannot do this")
        user = db.get(AppUser, principal.user_id)
        if user is not None and user.must_change_password:
            raise ApiError(403, "password_change_required", "Change your password first")
        return principal

    return check


def require_any_role(*roles: AppRole) -> Callable[..., Principal]:
    """Allows exactly these roles; used where the two coordinators have different jobs."""
    allowed = frozenset(roles)

    def check(
        principal: Principal = Depends(get_principal), db: Session = DbDependency
    ) -> Principal:
        if principal.role not in allowed:
            raise ApiError(403, "forbidden", "Your role cannot do this")
        user = db.get(AppUser, principal.user_id)
        if user is not None and user.must_change_password:
            raise ApiError(403, "password_change_required", "Change your password first")
        return principal

    return check


def require_permission(*permissions: str) -> Callable[..., Principal]:
    """Allows users who hold `permission` (role defaults or the Admin's per-user choice). With
    several, holding any one of them is enough."""

    def check(
        principal: Principal = Depends(get_principal), db: Session = DbDependency
    ) -> Principal:
        if not any(principal.can(permission) for permission in permissions):
            raise ApiError(403, "forbidden", "You do not have permission to do this")
        user = db.get(AppUser, principal.user_id)
        if user is not None and user.must_change_password:
            raise ApiError(403, "password_change_required", "Change your password first")
        return principal

    return check


# Campaign Coordinator plans and runs campaigns (patients, members, calls) but not the worklist.
CAMPAIGN_PLANNERS = frozenset({AppRole.ADMIN, AppRole.CAMPAIGN_COORDINATOR})
# Staff Coordinator supervises the worklist and the Staff: callbacks, appointments,
# care-gap follow-up, and resolving any item. Cannot create or run campaigns.
WORKLIST_SUPERVISORS = frozenset({AppRole.ADMIN, AppRole.STAFF_COORDINATOR})
# Staff claim and resolve worklist items; the Campaign Coordinator does not work the worklist.
WORKLIST_WORKERS = frozenset({*WORKLIST_SUPERVISORS, AppRole.STAFF})

any_signed_in_user = require_role(AppRole.STAFF)
coordinator_or_admin = require_role(AppRole.STAFF_COORDINATOR)
admin_only = require_role(AppRole.ADMIN)
campaign_planner = require_any_role(*CAMPAIGN_PLANNERS)
worklist_supervisor = require_any_role(*WORKLIST_SUPERVISORS)
worklist_worker = require_any_role(*WORKLIST_WORKERS)
