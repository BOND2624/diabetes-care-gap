"""Worklist items are assigned by the system from the concern they are about; nobody claims."""

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.access.models import AuditEvent
from app.outreach.enums import AppRole, WorklistStatus
from app.outreach.models import WorklistItem
from tests.conftest import (
    API,
    add_member,
    add_patient,
    add_user,
    auth_header,
    create_campaign_via_api,
)

Headers = dict[str, str]


def new_item(
    client: TestClient, db: Session, headers: Headers, item_type: str, reason: str
) -> dict[str, object]:
    planner = auth_header(add_user(db, AppRole.CAMPAIGN_COORDINATOR))
    campaign_id = create_campaign_via_api(client, planner)
    member = add_member(db, campaign_id, add_patient(db))
    response = client.post(
        f"{API}/worklist",
        json={
            "campaign_member_id": member.campaign_member_id,
            "item_type": item_type,
            "reason": reason,
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_a_general_callback_goes_to_the_least_busy_staff_member(
    client: TestClient, db: Session, staff_coordinator_headers: Headers
) -> None:
    busy = add_user(db, AppRole.STAFF)
    free = add_user(db, AppRole.STAFF)
    first = new_item(client, db, staff_coordinator_headers, "callback", "Call back tomorrow")
    second = new_item(client, db, staff_coordinator_headers, "callback", "Call back Friday")

    assert first["status"] == "assigned" and first["assignment_source"] == "automatic"
    assert first["assigned_role"] == "staff" and first["assigned_at"]
    assert first["concern_label"] == "General callback"
    # One each: the second goes to whoever had fewer open items.
    assert {first["assigned_to"], second["assigned_to"]} == {busy.user_id, free.user_id}
    saved = db.get(WorklistItem, first["worklist_item_id"])
    assert saved is not None and saved.claimed_by == first["assigned_to"]  # stored in the DB
    events = db.scalars(
        select(AuditEvent.action_type).where(AuditEvent.resource_id == first["worklist_item_id"])
    ).all()
    assert "worklist.auto_assign" in events


def test_each_concern_goes_to_the_role_its_rule_names(
    client: TestClient, db: Session, staff_coordinator_headers: Headers
) -> None:
    add_user(db, AppRole.STAFF)
    cases = {
        "Clinical question for a nurse": ("clinical", "staff_coordinator"),
        "Emergency": ("emergency", "staff_coordinator"),
        "Patient cannot afford the copay (cost)": ("cost", "staff_coordinator"),
        "Needs a ride: transportation": ("transport_or_scheduling", "staff_coordinator"),
    }
    for reason, (concern, role) in cases.items():
        item = new_item(client, db, staff_coordinator_headers, "escalation", reason)
        assert (item["concern"], item["assigned_role"]) == (concern, role), reason
        assert item["status"] == "assigned"


def test_with_nobody_to_take_it_the_item_waits_unassigned_and_the_admin_is_alerted(
    client: TestClient, db: Session, admin_headers: Headers
) -> None:
    # Only an Admin exists: no Staff and no Staff Coordinator can be given the item.
    item = new_item(client, db, admin_headers, "callback", "Call back later")
    assert (item["status"], item["assigned_to"]) == ("unassigned", None)
    assert item["assigned_role"] == "staff_coordinator"

    alerts = client.get(f"{API}/worklist/alerts", headers=admin_headers).json()
    assert alerts == {
        "unassigned": 1,
        "message": "One Worklist item could not be assigned because no active authorized "
        "user was available.",
    }
    queue = client.get(
        f"{API}/worklist", params={"status": "unassigned"}, headers=admin_headers
    ).json()
    assert [row["worklist_item_id"] for row in queue["items"]] == [item["worklist_item_id"]]


def test_an_inactive_person_is_never_given_an_item(
    client: TestClient, db: Session, staff_coordinator_headers: Headers
) -> None:
    gone = add_user(db, AppRole.STAFF)
    gone.is_active = False
    db.commit()
    item = new_item(client, db, staff_coordinator_headers, "callback", "Call back")
    assert item["assigned_to"] != gone.user_id
    assert item["assigned_role"] == "staff_coordinator"  # no active Staff: the fallback role


def test_staff_see_and_open_only_their_own_items(
    client: TestClient, db: Session, staff_coordinator_headers: Headers
) -> None:
    owner = add_user(db, AppRole.STAFF)
    item = new_item(client, db, staff_coordinator_headers, "callback", "Call back")
    other = add_user(db, AppRole.STAFF)
    restricted = new_item(client, db, staff_coordinator_headers, "escalation", "Emergency")
    assert item["assigned_to"] == owner.user_id

    mine = client.get(f"{API}/worklist", headers=auth_header(owner)).json()["items"]
    assert [row["worklist_item_id"] for row in mine] == [item["worklist_item_id"]]
    theirs = client.get(f"{API}/worklist", headers=auth_header(other)).json()["items"]
    assert restricted["worklist_item_id"] not in [row["worklist_item_id"] for row in theirs]
    every = client.get(f"{API}/worklist", headers=staff_coordinator_headers).json()["items"]
    assert restricted["worklist_item_id"] in [row["worklist_item_id"] for row in every]


def test_the_assigned_person_starts_then_resolves_an_item(
    client: TestClient, db: Session, staff_coordinator_headers: Headers
) -> None:
    owner = add_user(db, AppRole.STAFF)
    item = new_item(client, db, staff_coordinator_headers, "callback", "Call back")
    url = f"{API}/worklist/{item['worklist_item_id']}"
    someone_else = auth_header(add_user(db, AppRole.STAFF))

    assert client.post(f"{url}/start", headers=someone_else).status_code == 403
    started = client.post(f"{url}/start", headers=auth_header(owner)).json()
    assert started["status"] == WorklistStatus.IN_PROGRESS.value
    resolved = client.post(
        f"{url}/resolve", json={"resolution_notes": "Called back"}, headers=auth_header(owner)
    ).json()
    assert resolved["status"] == "resolved"
    # The audit lines say which item, which patient, what about and whose it is.
    details = dict(
        db.execute(
            select(AuditEvent.action_type, AuditEvent.change_description).where(
                AuditEvent.resource_id == item["worklist_item_id"],
                AuditEvent.action_type.in_(("worklist.start", "worklist.resolve")),
            )
        ).all()
    )
    expected = (
        f"{item['reference']} · {item['patient_id']} · General callback (Call back) · "
        f"assigned to {owner.full_name}"
    )
    assert details == {"worklist.start": expected, "worklist.resolve": expected}
