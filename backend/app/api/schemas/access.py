from datetime import datetime

from pydantic import BaseModel, EmailStr, Field

from app.api.schemas.common import OrmModel
from app.outreach.enums import AppRole

PASSWORD = Field(min_length=10, max_length=72)  # bcrypt reads at most 72 bytes


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    must_change_password: bool
    user_id: str
    full_name: str
    role: AppRole
    screens: list[str]  # the first entry is the landing screen for this role
    permissions: list[str] = []  # what this user may do (app/access/permissions.py)


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = PASSWORD


class UserOut(OrmModel):
    user_id: str
    email: str
    full_name: str
    role: AppRole
    must_change_password: bool
    is_active: bool
    created_at: datetime


class CurrentUserOut(UserOut):
    screens: list[str]
    permissions: list[str] = []


class PermissionOption(BaseModel):
    key: str
    group: str
    label: str


class UserPermissionsOut(BaseModel):
    user_id: str
    role: AppRole
    permissions: list[str]  # what the user has now
    role_defaults: list[str]  # what their role gives by default
    is_custom: bool  # an Admin changed them from the role defaults
    editable: bool  # False for Admins: they always have everything
    catalog: list[PermissionOption]


class UserPermissionsUpdate(BaseModel):
    # The full list to grant; null puts the user back on their role's defaults.
    permissions: list[str] | None


class RoleOption(BaseModel):
    value: AppRole
    label: str


class UserInvite(BaseModel):
    email: EmailStr
    username: str = Field(min_length=1, max_length=200)  # stored in app_users.full_name
    role: AppRole


class InvitedUserOut(BaseModel):
    user_id: str
    email: str
    username: str
    role: AppRole
    must_change_password: bool
    temporary_password: str  # shown once: only its hash is stored
    temporary_password_expires_at: datetime


class TemporaryPasswordOut(BaseModel):
    temporary_password: str  # shown once: only its hash is stored
    temporary_password_expires_at: datetime


class UserUpdate(BaseModel):
    full_name: str | None = None
    role: AppRole | None = None
    is_active: bool | None = None


class SettingOut(OrmModel):
    setting_key: str
    setting_value: str


class SettingUpdate(BaseModel):
    setting_value: str


class AuditEventOut(OrmModel):
    audit_id: str
    actor_user_id: str | None
    action_type: str
    resource_type: str
    resource_id: str
    change_description: str
    occurred_at: datetime
    actor_email: str | None = None  # None for system actions (seed, scheduler, AI agent)


class SettingsBulkUpdate(BaseModel):
    values: dict[str, str]  # setting_key -> setting_value


class ServiceHealthOut(BaseModel):
    service: str
    status: str  # healthy | down | mock | configured | not_configured
