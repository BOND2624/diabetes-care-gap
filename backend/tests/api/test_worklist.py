from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.outreach.enums import AppRole
from tests.conftest import (
    API,
    add_member,
    add_patient,
    add_user,
    auth_header,
    create_campaign_via_api,
)

Headers = dict[str, str]


def add_item(
    client: TestClient, db: Session, headers: Headers, reason: str = "Clinical question"
) -> str:
    """The Campaign Coordinator creates the campaign; `headers` (a supervisor) adds the item."""
    planner = auth_header(add_user(db, AppRole.CAMPAIGN_COORDINATOR))
    campaign_id = create_campaign_via_api(client, planner)
    member = add_member(db, campaign_id, add_patient(db))
    response = client.post(
        f"{API}/worklist",
        json={
            "campaign_member_id": member.campaign_member_id,
            "item_type": "escalation",
            "reason": reason,
        },
        headers=headers,
    )
    return response.json()["worklist_item_id"]


def test_worklist_has_no_priority_and_lists_oldest_first(
    client: TestClient, db: Session, staff_coordinator_headers: Headers
) -> None:
    for reason in ("First", "Second", "Third"):
        add_item(client, db, staff_coordinator_headers, reason)
    items = client.get(f"{API}/worklist", headers=staff_coordinator_headers).json()["items"]
    assert [item["reason"] for item in items] == ["First", "Second", "Third"]
    assert all("priority" not in item for item in items)


def test_priority_is_no_longer_a_filter_or_an_update(
    client: TestClient, db: Session, staff_coordinator_headers: Headers
) -> None:
    item_id = add_item(client, db, staff_coordinator_headers)
    # Unknown query parameters and body fields are ignored, never stored or used to rank.
    listed = client.get(f"{API}/worklist?priority=P0", headers=staff_coordinator_headers)
    assert listed.json()["total"] == 1
    patched = client.patch(
        f"{API}/worklist/{item_id}", json={"priority": "P0"}, headers=staff_coordinator_headers
    )
    assert patched.status_code == 200
    assert "priority" not in patched.json()


def assign(client: TestClient, headers: Headers, item_id: str, user_id: str | None):  # noqa: ANN201
    return client.post(
        f"{API}/worklist/{item_id}/assign", json={"user_id": user_id}, headers=headers
    )


def test_there_is_no_claiming_any_more(
    client: TestClient, db: Session, staff_coordinator_headers: Headers, staff_headers: Headers
) -> None:
    item_id = add_item(client, db, staff_coordinator_headers)
    response = client.post(f"{API}/worklist/{item_id}/claim", headers=staff_headers)
    assert response.status_code in (404, 405)


def test_a_coordinator_assigns_and_reassigns_an_item(
    client: TestClient, db: Session, staff_coordinator_headers: Headers
) -> None:
    first = add_user(db, AppRole.STAFF)
    second = add_user(db, AppRole.STAFF)
    item_id = add_item(client, db, staff_coordinator_headers)

    people = client.get(f"{API}/worklist/assignees", headers=staff_coordinator_headers).json()
    assert {first.user_id, second.user_id} <= {person["user_id"] for person in people}
    assert all(person["role"] != "campaign_coordinator" for person in people)

    assigned = assign(client, staff_coordinator_headers, item_id, first.user_id).json()
    assert (assigned["status"], assigned["assigned_to"]) == ("assigned", first.user_id)
    assert assigned["assignment_source"] == "manual"
    moved = assign(client, staff_coordinator_headers, item_id, second.user_id).json()
    assert moved["assigned_to"] == second.user_id
    cleared = assign(client, staff_coordinator_headers, item_id, None).json()
    assert (cleared["status"], cleared["assigned_to"]) == ("unassigned", None)


def test_only_people_who_work_the_worklist_can_be_assigned(
    client: TestClient, db: Session, staff_coordinator_headers: Headers
) -> None:
    planner = add_user(db, AppRole.CAMPAIGN_COORDINATOR)
    item_id = add_item(client, db, staff_coordinator_headers)
    response = assign(client, staff_coordinator_headers, item_id, planner.user_id)
    assert response.json()["error"] == "not_assignable"


def test_staff_cannot_assign_items(
    client: TestClient, db: Session, staff_coordinator_headers: Headers, staff_headers: Headers
) -> None:
    item_id = add_item(client, db, staff_coordinator_headers)
    staff = add_user(db, AppRole.STAFF)
    assert assign(client, staff_headers, item_id, staff.user_id).status_code == 403


def test_the_assigned_person_or_a_coordinator_resolves_others_cannot(
    client: TestClient, db: Session, staff_coordinator_headers: Headers
) -> None:
    owner = add_user(db, AppRole.STAFF)
    other_staff = auth_header(add_user(db, AppRole.STAFF))
    item_id = add_item(client, db, staff_coordinator_headers)
    assign(client, staff_coordinator_headers, item_id, owner.user_id)
    url = f"{API}/worklist/{item_id}/resolve"
    body = {"resolution_notes": "Called the patient"}

    assert client.post(url, json=body, headers=other_staff).status_code == 403
    resolved = client.post(url, json=body, headers=auth_header(owner)).json()
    assert resolved["status"] == "resolved"
    assert resolved["resolved_by"] == owner.user_id
    # A resolved item is finished: it cannot be reassigned or resolved again.
    assert assign(client, staff_coordinator_headers, item_id, owner.user_id).status_code == 409
    again = client.post(url, json=body, headers=staff_coordinator_headers)
    assert again.json()["error"] == "already_resolved"


def test_campaign_coordinator_does_not_work_the_worklist(
    client: TestClient,
    db: Session,
    staff_coordinator_headers: Headers,
    coordinator_headers: Headers,
) -> None:
    item_id = add_item(client, db, staff_coordinator_headers)
    assigned = assign(client, coordinator_headers, item_id, None)
    callback = client.patch(
        f"{API}/worklist/{item_id}",
        json={"callback_at": "2026-12-01T15:00:00Z"},
        headers=coordinator_headers,
    )
    assert assigned.status_code == 403
    assert callback.status_code == 403
