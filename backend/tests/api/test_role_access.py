"""Every endpoint is checked against all four roles."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.main import app
from app.outreach.enums import AppRole
from tests.conftest import API, add_user, auth_header

PUBLIC = {("POST", "/api/v1/auth/login")}
SIGNED_IN_ONLY = {
    ("POST", "/api/v1/auth/change-password"),
    ("GET", "/api/v1/auth/me"),
    ("POST", "/api/v1/auth/refresh"),
}
ADMIN = (AppRole.ADMIN,)
COORDINATOR = (AppRole.ADMIN, AppRole.STAFF_COORDINATOR, AppRole.CAMPAIGN_COORDINATOR)
ANY = (*COORDINATOR, AppRole.STAFF)
# The two coordinators have different jobs (app/access/roles.py).
PLANNER = (AppRole.ADMIN, AppRole.CAMPAIGN_COORDINATOR)
# Chat: planners, and the people working the Worklist (Start Chat on their item).
CHAT_ROLES = (*PLANNER, AppRole.STAFF_COORDINATOR, AppRole.STAFF)
SUPERVISOR = (AppRole.ADMIN, AppRole.STAFF_COORDINATOR)
WORKER = (*SUPERVISOR, AppRole.STAFF)

# (method, path, roles allowed). Unknown ids return 404 or 422 only after the role check passes.
ROLE_RULES = [
    ("GET", "/users", ADMIN),
    ("GET", "/users/roles", ADMIN),
    ("POST", "/users/invite", ADMIN),
    ("PATCH", "/users/x", ADMIN),
    ("POST", "/users/x/reset-password", ADMIN),
    ("GET", "/users/x/permissions", ADMIN),
    ("PUT", "/users/x/permissions", ADMIN),
    ("GET", "/settings", COORDINATOR),
    ("PUT", "/settings/x", ADMIN),
    ("PUT", "/settings", ADMIN),
    ("GET", "/settings/health", ADMIN),
    ("GET", "/audit-events", ADMIN),
    ("GET", "/care-gap-types", ANY),
    ("POST", "/care-gap-types", ADMIN),
    ("PATCH", "/care-gap-types/x", ADMIN),
    ("GET", "/call-outcome-codes", ANY),
    ("POST", "/call-outcome-codes", ADMIN),
    ("PATCH", "/call-outcome-codes/x", ADMIN),
    ("GET", "/patients", ANY),
    ("POST", "/patients", PLANNER),
    ("POST", "/patients/import", PLANNER),
    ("GET", "/patients/x", ANY),
    ("GET", "/patients/x/care-gaps", ANY),
    ("GET", "/patients/x/campaigns", ANY),
    ("GET", "/campaigns/x/capacity", ANY),
    ("POST", "/campaigns/x/add-slots", ADMIN),
    ("GET", "/appointment-slots/availability", ANY),
    ("GET", "/agent-calendar", ANY),
    ("GET", "/call-schedule", ANY),
    ("GET", "/call-schedule/day", ANY),
    ("GET", "/patient-call/patients", PLANNER),
    ("POST", "/patient-call/preview", PLANNER),
    ("POST", "/patient-call/finish", PLANNER),
    ("GET", "/chat/threads", PLANNER),
    # One patient's thread: planners, and Worklist workers for a patient they have an open
    # item for (checked per patient: tests/scenarios/test_chat.py).
    ("GET", "/chat/threads/x", CHAT_ROLES),
    ("POST", "/chat/threads/x/conversations", CHAT_ROLES),
    ("POST", "/chat/conversations/x/messages", CHAT_ROLES),
    ("POST", "/chat/conversations/x/end", CHAT_ROLES),
    ("POST", "/patients/x/care-gaps", PLANNER),
    ("PATCH", "/care-gaps/x", SUPERVISOR),
    ("GET", "/campaigns", ANY),
    ("POST", "/campaigns", PLANNER),
    ("GET", "/campaigns/x", ANY),
    ("PATCH", "/campaigns/x", PLANNER),
    ("POST", "/campaigns/x/submit", PLANNER),
    ("POST", "/campaigns/x/approve", ADMIN),
    ("POST", "/campaigns/x/start", PLANNER),
    ("POST", "/campaigns/x/complete", PLANNER),
    ("POST", "/campaigns/x/build-members", PLANNER),
    ("GET", "/campaigns/x/members", ANY),
    ("POST", "/campaigns/x/run-batch", PLANNER),
    ("POST", "/campaigns/x/send-back", ADMIN),
    ("POST", "/campaigns/x/approve-and-start", ADMIN),
    ("POST", "/campaigns/x/reject", ADMIN),
    ("GET", "/campaign-eligibility", PLANNER),
    ("GET", "/campaigns/x/candidates", PLANNER),
    ("POST", "/campaigns/x/members", ADMIN),
    ("POST", "/campaigns/x/members/remove", ADMIN),
    ("PUT", "/campaigns/x/selection", ADMIN),
    ("POST", "/campaigns/x/reopen", ADMIN),
    ("PATCH", "/campaign-members/x", PLANNER),
    ("GET", "/outreach-attempts", ANY),
    ("POST", "/outreach-attempts", PLANNER),
    ("PATCH", "/outreach-attempts/x", PLANNER),
    ("POST", "/outreach-attempts/x/outcomes", PLANNER),
    ("GET", "/call-outcomes", ANY),
    ("PATCH", "/call-outcomes/x", PLANNER),
    ("GET", "/conversations", ANY),
    ("POST", "/conversations", PLANNER),
    ("GET", "/conversations/x", ANY),
    ("GET", "/patients/x/call-history", ANY),
    ("POST", "/conversations/x/verify", PLANNER),
    ("POST", "/conversations/x/turns", PLANNER),
    ("PATCH", "/conversations/x/close", PLANNER),
    ("GET", "/worklist", ANY),
    ("POST", "/worklist", SUPERVISOR),
    ("GET", "/worklist/assignees", SUPERVISOR),
    ("GET", "/worklist/alerts", SUPERVISOR),
    ("GET", "/worklist/x", ANY),
    ("POST", "/worklist/x/start", WORKER),
    ("POST", "/worklist/x/assign", SUPERVISOR),
    ("POST", "/worklist/x/resolve", WORKER),
    ("PATCH", "/worklist/x", SUPERVISOR),
    ("GET", "/appointment-slots", ANY),
    ("GET", "/appointment-slots/next-dates", ANY),
    ("POST", "/appointment-slots", ADMIN),
    ("POST", "/appointment-slots/x/reserve", SUPERVISOR),
    ("POST", "/appointments", SUPERVISOR),
    ("GET", "/appointments", ANY),
    ("PATCH", "/appointments/x", SUPERVISOR),
    ("GET", "/dashboard/summary", ANY),
    ("GET", "/dashboard/outcomes", ANY),
    ("GET", "/dashboard/ai-performance", ANY),
    ("GET", "/dashboard/calls-per-day", ANY),
    ("GET", "/dashboard/capacity", ANY),
    ("GET", "/dashboard/export/calls.csv", ANY),
]


def _all_versioned_routes() -> set[tuple[str, str]]:
    return {
        (method.upper(), path)
        for path, operations in app.openapi()["paths"].items()
        if path.startswith(API)
        for method in operations
    }


def _as_template(path: str) -> str:
    """/users/x matches /users/{user_id}: compare with every id replaced."""
    return "/".join("{}" if part.startswith("{") else part for part in path.split("/"))


def test_role_rules_cover_every_endpoint() -> None:
    covered = {
        (method, _as_template(API + path.replace("/x", "/{}"))) for method, path, _ in ROLE_RULES
    }
    routes = {
        (method, _as_template(path))
        for method, path in _all_versioned_routes() - PUBLIC - SIGNED_IN_ONLY
    }
    assert routes == covered


@pytest.mark.parametrize("method,path", sorted(_all_versioned_routes() - PUBLIC))
def test_endpoint_without_token_returns_401(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, path.replace("{", "").replace("}", "")).status_code == 401


@pytest.mark.parametrize("role", list(AppRole))
@pytest.mark.parametrize("method,path,allowed", ROLE_RULES)
def test_endpoint_with_role_enforces_rule(
    client: TestClient,
    db: Session,
    method: str,
    path: str,
    allowed: tuple[AppRole, ...],
    role: AppRole,
) -> None:
    headers = auth_header(add_user(db, role))
    response = client.request(method, f"{API}{path}", headers=headers)
    if role in allowed:
        assert response.status_code != 403, response.text
    else:
        assert response.status_code == 403
        assert response.json()["error"] == "forbidden"
