"""The Audit Log screen filters by user email and part of the action, and shows the email."""

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.outreach.enums import AppRole
from tests.conftest import API, TEST_PASSWORD, add_user, create_campaign_via_api

Headers = dict[str, str]


def test_sign_in_is_audited(client: TestClient, db: Session, admin_headers: Headers) -> None:
    user = add_user(db, AppRole.STAFF)
    client.post(f"{API}/auth/login", json={"email": user.email, "password": TEST_PASSWORD})
    events = client.get(
        f"{API}/audit-events", params={"action": "user.sign_in"}, headers=admin_headers
    ).json()["items"]
    assert [event["actor_email"] for event in events] == [user.email]


def test_filters_by_email_fragment_and_action_fragment(
    client: TestClient, db: Session, admin_headers: Headers, coordinator_headers: Headers
) -> None:
    create_campaign_via_api(client, coordinator_headers)
    by_email = client.get(
        f"{API}/audit-events", params={"actor_email": "CAMPAIGN_COORD"}, headers=admin_headers
    ).json()["items"]
    assert by_email and all("campaign_coordinator" in e["actor_email"] for e in by_email)

    by_action = client.get(
        f"{API}/audit-events", params={"action_contains": "campaign"}, headers=admin_headers
    ).json()["items"]
    # Creating a campaign also builds its member list.
    assert {event["action_type"] for event in by_action} == {
        "campaign.create",
        "campaign.build_members",
    }


def test_percent_sign_is_matched_literally(client: TestClient, admin_headers: Headers) -> None:
    response = client.get(f"{API}/audit-events", params={"actor_email": "%"}, headers=admin_headers)
    assert response.json()["items"] == []
