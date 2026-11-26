"""Sign-in contract. The app-managed provider is used now; Entra ID can implement this later."""

from dataclasses import dataclass
from typing import Protocol

from app.access.permissions import ROLE_DEFAULTS
from app.outreach.enums import AppRole


@dataclass(frozen=True)
class Principal:
    user_id: str
    role: AppRole
    # The signed-in user's permissions; None means the role's defaults (app/access/permissions).
    permissions: frozenset[str] | None = None

    def can(self, permission: str) -> bool:
        granted = self.permissions if self.permissions is not None else ROLE_DEFAULTS[self.role]
        return permission in granted


class IdentityProvider(Protocol):
    def authenticate(self, email: str, password: str) -> str: ...  # returns signed token
    def verify(self, token: str) -> Principal: ...
