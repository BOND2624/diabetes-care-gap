from fastapi import APIRouter
from sqlalchemy import select

from app.access.app_identity import AppIdentityProvider
from app.access.models import AppUser
from app.access.permissions import effective_permissions
from app.access.roles import screens_for
from app.access.users import change_own_password, get_user
from app.api.dependencies import DbSession, SignedInUser
from app.api.schemas.access import (
    ChangePasswordRequest,
    CurrentUserOut,
    LoginRequest,
    TokenResponse,
    UserOut,
)
from app.core.security import create_token

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login")
def login(body: LoginRequest, db: DbSession) -> TokenResponse:
    token = AppIdentityProvider(db).authenticate(body.email, body.password)
    user = db.scalar(select(AppUser).where(AppUser.email == body.email.lower()))
    return TokenResponse(
        access_token=token,
        must_change_password=user.must_change_password,
        user_id=user.user_id,
        full_name=user.full_name,
        role=user.role,
        screens=screens_for(user.role),
        permissions=sorted(effective_permissions(user.role, user.permissions)),
    )


@router.post("/refresh")
def refresh(db: DbSession, principal: SignedInUser) -> dict[str, str]:
    """A fresh token for someone still working, so an active session never times out.

    Needs a valid token, so it cannot bring back an expired session; a disabled account is
    refused (the token is checked against the user on every request). The screen calls it
    only while the person is active, and signs out after 30 minutes without activity.
    """
    user = get_user(db, principal.user_id)
    return {"access_token": create_token(user.user_id, user.role.value)}


@router.post("/change-password", status_code=204)
def change_password(body: ChangePasswordRequest, db: DbSession, principal: SignedInUser) -> None:
    change_own_password(db, principal.user_id, body.current_password, body.new_password)


@router.get("/me")
def me(db: DbSession, principal: SignedInUser) -> CurrentUserOut:
    user = get_user(db, principal.user_id)
    profile = UserOut.model_validate(user).model_dump()
    return CurrentUserOut(
        **profile,
        screens=screens_for(user.role),
        permissions=sorted(effective_permissions(user.role, user.permissions)),
    )
