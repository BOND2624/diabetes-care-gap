"""Per-user permissions, set by an Admin on the Role Permissions screen.

Every non-Admin user starts with the defaults of their role, which are exactly the rules the
app had before permissions became editable. An Admin can tick or untick any permission below
for one person; that person's list is then stored in app_users.permissions (JSON), and an
empty value means "use the role defaults again".

Admins always have every permission, and the Admin-only powers (users and permissions, audit
log, settings, approving campaigns, slots and lookups) are not in this list at all, so nobody
can lock the Admin out or grant themselves admin rights.
"""

import json
from dataclasses import dataclass

from app.outreach.enums import AppRole


@dataclass(frozen=True)
class Permission:
    key: str
    group: str
    label: str


CATALOG: tuple[Permission, ...] = (
    Permission("view_dashboard", "Dashboard", "View dashboard"),
    Permission("view_campaigns", "Campaign", "View campaigns"),
    Permission("edit_campaigns", "Campaign", "Create, edit and submit campaigns"),
    Permission("run_campaigns", "Campaign", "Build, start, run and complete campaigns"),
    Permission("view_patients", "Patient", "View patients"),
    Permission("add_patients", "Patient", "Add patients and care gaps"),
    Permission("update_care_gaps", "Patient", "Update care-gap status"),
    Permission("view_conversations", "Conversation", "View conversations"),
    Permission("view_worklist", "Worklist", "View worklist"),
    # Key kept for stored permissions; there is no claiming any more (items are assigned).
    Permission("claim_worklist", "Worklist", "Be assigned worklist items and resolve them"),
    Permission(
        "manage_worklist", "Worklist", "Assign items, add items, set callbacks, resolve any item"
    ),
    Permission("view_appointments", "Appointments", "View appointments"),
    Permission("manage_appointments", "Appointments", "Book and update appointments"),
)
KEYS = frozenset(permission.key for permission in CATALOG)

VIEW_ALL = frozenset(key for key in KEYS if key.startswith("view_"))
ROLE_DEFAULTS: dict[AppRole, frozenset[str]] = {
    AppRole.ADMIN: KEYS,
    AppRole.CAMPAIGN_COORDINATOR: VIEW_ALL | {"edit_campaigns", "run_campaigns", "add_patients"},
    AppRole.STAFF_COORDINATOR: VIEW_ALL
    | {"update_care_gaps", "claim_worklist", "manage_worklist", "manage_appointments"},
    AppRole.STAFF: VIEW_ALL | {"claim_worklist"},
}


def effective_permissions(role: AppRole, stored: str | None) -> frozenset[str]:
    """What the user may do: everything for Admins, their own list if set, else the role's."""
    if role is AppRole.ADMIN or not stored:
        return ROLE_DEFAULTS[role]
    try:
        chosen = json.loads(stored)
    except ValueError:
        return ROLE_DEFAULTS[role]
    return frozenset(key for key in chosen if key in KEYS)


def serialize(permissions: list[str] | None) -> str | None:
    """Sorted JSON for the database; None means "use the role defaults"."""
    if permissions is None:
        return None
    return json.dumps(sorted(set(permissions)))
