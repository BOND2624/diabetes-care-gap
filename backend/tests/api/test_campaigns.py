from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.outreach.enums import ContactPreference
from app.outreach.models import CampaignMember
from tests.conftest import (
    API,
    add_gap,
    add_member,
    add_patient,
    create_campaign_via_api,
    move_campaign_to_running,
)


def test_campaign_defaults_come_from_settings(
    client: TestClient,
    db: Session,
    admin_headers: dict[str, str],
    coordinator_headers: dict[str, str],
) -> None:
    patient = add_patient(db)
    add_gap(db, patient, "A1c")
    client.put(f"{API}/settings/max_attempts", json={"setting_value": "7"}, headers=admin_headers)
    response = client.post(
        f"{API}/campaigns",
        json={
            "campaign_name": "Defaults",
            "start_date": "2026-01-01",
            "end_date": "2026-02-01",
            "gap_codes": ["A1c"],
            "patient_ids": [patient.patient_id],
        },
        headers=coordinator_headers,
    )
    assert response.json()["max_attempts"] == 7


def test_campaign_unknown_gap_rejected(
    client: TestClient, coordinator_headers: dict[str, str]
) -> None:
    response = client.post(
        f"{API}/campaigns",
        json={
            "campaign_name": "Bad",
            "start_date": "2026-01-01",
            "end_date": "2026-02-01",
            "gap_codes": ["NOPE"],
        },
        headers=coordinator_headers,
    )
    assert response.json()["error"] == "unknown_care_gap"


def test_campaign_status_order_rejects_jump(
    client: TestClient, coordinator_headers: dict[str, str], admin_headers: dict[str, str]
) -> None:
    campaign_id = create_campaign_via_api(client, coordinator_headers)
    response = client.post(f"{API}/campaigns/{campaign_id}/approve", headers=admin_headers)
    assert response.status_code == 409
    assert response.json()["error"] == "invalid_status_change"


def test_campaign_full_lifecycle_records_approver_and_audit(
    client: TestClient,
    db: Session,
    coordinator_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    campaign_id = create_campaign_via_api(client, coordinator_headers)
    add_member(db, campaign_id, add_patient(db))
    move_campaign_to_running(client, campaign_id, coordinator_headers, admin_headers)

    campaign = client.get(f"{API}/campaigns/{campaign_id}", headers=admin_headers).json()
    assert campaign["status"] == "running"
    assert campaign["approved_by"] is not None
    events = client.get(
        f"{API}/audit-events", params={"action": "campaign.approve"}, headers=admin_headers
    )
    assert events.json()["total"] == 1


def test_a_campaign_with_nobody_eligible_cannot_be_submitted(
    client: TestClient, db: Session, coordinator_headers: dict[str, str]
) -> None:
    campaign_id = create_campaign_via_api(client, coordinator_headers)
    submit = f"{API}/campaigns/{campaign_id}/submit"

    refused = client.post(submit, headers=coordinator_headers)
    assert refused.status_code == 409
    assert refused.json()["error"] == "no_eligible_members"

    add_member(db, campaign_id, add_patient(db))
    assert client.post(submit, headers=coordinator_headers).json()["status"] == "submitted"


def test_the_member_list_is_fixed_once_submitted_until_sent_back(
    client: TestClient,
    db: Session,
    coordinator_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    """The Admin approves exactly the list that will be called."""
    patient = add_patient(db)
    add_gap(db, patient, "Eye")
    campaign_id = create_campaign_via_api(client, coordinator_headers)
    build = f"{API}/campaigns/{campaign_id}/build-members"
    assert client.post(build, headers=coordinator_headers).json() == {"eligible": 1, "excluded": 0}
    client.post(f"{API}/campaigns/{campaign_id}/submit", headers=coordinator_headers)

    locked = client.post(build, headers=coordinator_headers)
    assert locked.status_code == 409 and locked.json()["error"] == "members_locked"
    client.post(f"{API}/campaigns/{campaign_id}/approve", headers=admin_headers)
    assert client.post(build, headers=coordinator_headers).json()["error"] == "members_locked"


def test_sending_back_unlocks_the_member_list(
    client: TestClient,
    db: Session,
    coordinator_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    add_gap(db, add_patient(db), "Eye")
    campaign_id = create_campaign_via_api(client, coordinator_headers)
    build = f"{API}/campaigns/{campaign_id}/build-members"
    client.post(build, headers=coordinator_headers)
    client.post(f"{API}/campaigns/{campaign_id}/submit", headers=coordinator_headers)
    client.post(
        f"{API}/campaigns/{campaign_id}/send-back",
        json={"reason": "Add the new patients"},
        headers=admin_headers,
    )
    add_gap(db, add_patient(db), "Eye")  # a patient added after the first list
    assert client.post(build, headers=coordinator_headers).json() == {"eligible": 2, "excluded": 0}


def test_creating_and_editing_a_draft_keep_its_member_list_matching_the_care_gap(
    client: TestClient, db: Session, coordinator_headers: dict[str, str]
) -> None:
    eye_patient = add_patient(db)
    add_gap(db, eye_patient, "Eye")
    a1c_patient = add_patient(db)
    add_gap(db, a1c_patient, "A1c")
    campaign_id = create_campaign_via_api(client, coordinator_headers)  # an Eye campaign
    url = f"{API}/campaigns/{campaign_id}"

    def member_ids() -> list[str]:
        members = client.get(f"{url}/members", headers=coordinator_headers).json()
        return [member["patient_id"] for member in members]

    # Created with its list: the patients selected on the form.
    assert member_ids() == [eye_patient.patient_id]
    client.patch(url, json={"campaign_name": "Renamed"}, headers=coordinator_headers)
    assert member_ids() == [eye_patient.patient_id]
    # A care-gap change needs a new selection for the new care gap...
    unselected = client.patch(url, json={"gap_codes": ["A1c"]}, headers=coordinator_headers)
    assert unselected.json()["error"] == "no_patients_selected"
    assert member_ids() == [eye_patient.patient_id]
    # ...which then replaces the list.
    client.patch(
        url,
        json={"gap_codes": ["A1c"], "patient_ids": [a1c_patient.patient_id]},
        headers=coordinator_headers,
    )
    assert member_ids() == [a1c_patient.patient_id]


def test_the_form_previews_who_is_eligible_without_saving(
    client: TestClient, db: Session, coordinator_headers: dict[str, str]
) -> None:
    called = add_patient(db, first_name="Called")
    add_gap(db, called, "Eye")
    no_consent = add_patient(db, first_name="Quiet", voice_consent=False)
    add_gap(db, no_consent, "Eye")
    add_gap(db, add_patient(db), "A1c")  # another care gap: not listed

    rows = client.get(
        f"{API}/campaign-eligibility", params={"care_gap_code": "Eye"}, headers=coordinator_headers
    ).json()
    assert [(row["patient_id"], row["eligible"], row["exclusion_reason"]) for row in rows] == [
        (called.patient_id, True, None),
        (no_consent.patient_id, False, "no_voice_consent"),
    ]
    assert db.scalar(select(func.count()).select_from(CampaignMember)) == 0


def test_admin_approves_a_draft_which_starts_it(
    client: TestClient,
    db: Session,
    coordinator_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    add_gap(db, add_patient(db), "Eye")
    campaign_id = create_campaign_via_api(client, coordinator_headers)
    url = f"{API}/campaigns/{campaign_id}"

    refused = client.post(f"{url}/approve-and-start", headers=coordinator_headers)
    assert refused.status_code == 403
    approved = client.post(f"{url}/approve-and-start", headers=admin_headers)
    assert approved.json()["status"] == "running"
    assert approved.json()["approved_by"] is not None
    again = client.post(f"{url}/approve-and-start", headers=admin_headers)
    assert again.json()["error"] == "invalid_status_change"


def test_a_draft_with_nobody_eligible_cannot_be_approved(
    client: TestClient, coordinator_headers: dict[str, str], admin_headers: dict[str, str]
) -> None:
    campaign_id = create_campaign_via_api(client, coordinator_headers)
    response = client.post(
        f"{API}/campaigns/{campaign_id}/approve-and-start", headers=admin_headers
    )
    assert response.json()["error"] == "no_eligible_members"


def test_admin_rejects_a_draft_with_a_reason_until_it_is_edited(
    client: TestClient,
    db: Session,
    coordinator_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    add_gap(db, add_patient(db), "Eye")
    campaign_id = create_campaign_via_api(client, coordinator_headers)
    url = f"{API}/campaigns/{campaign_id}"

    empty = client.post(f"{url}/reject", json={"reason": "  "}, headers=admin_headers)
    assert empty.json()["error"] == "reason_required"
    rejected = client.post(f"{url}/reject", json={"reason": "Wrong dates"}, headers=admin_headers)
    assert rejected.json()["status"] == "draft"
    assert rejected.json()["send_back_reason"] == "Wrong dates"
    # Once the coordinator edits it, the note goes and the Admin can approve it.
    edited = client.patch(url, json={"end_date": "2099-06-30"}, headers=coordinator_headers)
    assert edited.json()["send_back_reason"] is None
    assert client.post(f"{url}/approve-and-start", headers=admin_headers).json()["status"] == (
        "running"
    )
    late = client.post(f"{url}/reject", json={"reason": "x"}, headers=admin_headers)
    assert late.json()["error"] == "invalid_status_change"


def test_a_campaign_has_an_optional_description(
    client: TestClient, db: Session, coordinator_headers: dict[str, str]
) -> None:
    patient = add_patient(db)
    add_gap(db, patient, "Eye")
    created = client.post(
        f"{API}/campaigns",
        json={
            "campaign_name": "Described",
            "description": "  Patients overdue for their eye exam this year.  ",
            "start_date": "2099-01-01",
            "end_date": "2099-02-01",
            "gap_codes": ["Eye"],
            "patient_ids": [patient.patient_id],
        },
        headers=coordinator_headers,
    ).json()
    assert created["description"] == "Patients overdue for their eye exam this year."
    plain = create_campaign_via_api(client, coordinator_headers)
    assert (
        client.get(f"{API}/campaigns/{plain}", headers=coordinator_headers).json()["description"]
        == ""
    )


def test_rebuilding_drops_patients_who_no_longer_match(
    client: TestClient, db: Session, coordinator_headers: dict[str, str]
) -> None:
    from app.outreach.enums import CareGapStatus

    stays = add_patient(db)
    add_gap(db, stays, "Eye")
    leaves = add_patient(db)
    leaving_gap = add_gap(db, leaves, "Eye")
    campaign_id = create_campaign_via_api(client, coordinator_headers)
    url = f"{API}/campaigns/{campaign_id}"
    client.patch(url, json={"gap_codes": ["Eye"]}, headers=coordinator_headers)
    assert client.post(f"{url}/build-members", headers=coordinator_headers).json()["eligible"] == 2

    leaving_gap.status = CareGapStatus.CLOSED  # e.g. the exam was done meanwhile
    db.commit()
    assert client.post(f"{url}/build-members", headers=coordinator_headers).json()["eligible"] == 1
    members = client.get(f"{url}/members", headers=coordinator_headers).json()
    assert [member["patient_id"] for member in members] == [stays.patient_id]


def completed_campaign(
    client: TestClient, db: Session, coordinator: dict[str, str], admin: dict[str, str]
) -> str:
    campaign_id = create_campaign_via_api(client, coordinator)  # dates 2020 to 2099
    add_member(db, campaign_id, add_patient(db))
    move_campaign_to_running(client, campaign_id, coordinator, admin)
    client.post(f"{API}/campaigns/{campaign_id}/complete", headers=coordinator)
    return campaign_id


def test_an_admin_can_reopen_a_campaign_completed_by_mistake(
    client: TestClient,
    db: Session,
    coordinator_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    campaign_id = completed_campaign(client, db, coordinator_headers, admin_headers)
    url = f"{API}/campaigns/{campaign_id}/reopen"

    no_reason = client.post(url, json={"reason": "   "}, headers=admin_headers)
    assert no_reason.json()["error"] == "reason_required"

    reopened = client.post(url, json={"reason": "Completed by mistake"}, headers=admin_headers)
    assert reopened.json()["status"] == "running"
    events = client.get(
        f"{API}/audit-events", params={"action": "campaign.reopen"}, headers=admin_headers
    ).json()
    assert events["items"][0]["change_description"] == "Completed by mistake"

    again = client.post(url, json={"reason": "Twice"}, headers=admin_headers)
    assert again.json()["error"] == "invalid_status_change"  # it is running, not completed


def test_only_an_admin_can_reopen(
    client: TestClient,
    db: Session,
    coordinator_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    campaign_id = completed_campaign(client, db, coordinator_headers, admin_headers)
    response = client.post(
        f"{API}/campaigns/{campaign_id}/reopen",
        json={"reason": "Please"},
        headers=coordinator_headers,
    )
    assert response.status_code == 403


def test_a_campaign_whose_dates_have_ended_stays_completed(
    client: TestClient,
    db: Session,
    coordinator_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    from datetime import date

    from app.outreach.models import Campaign

    campaign_id = completed_campaign(client, db, coordinator_headers, admin_headers)
    db.get(Campaign, campaign_id).end_date = date(2021, 1, 1)
    db.commit()
    response = client.post(
        f"{API}/campaigns/{campaign_id}/reopen", json={"reason": "Late"}, headers=admin_headers
    )
    assert response.json()["error"] == "campaign_dates_passed"


def test_campaign_edit_rejected_after_draft(
    client: TestClient, db: Session, coordinator_headers: dict[str, str]
) -> None:
    campaign_id = create_campaign_via_api(client, coordinator_headers)
    add_member(db, campaign_id, add_patient(db))
    client.post(f"{API}/campaigns/{campaign_id}/submit", headers=coordinator_headers)
    response = client.patch(
        f"{API}/campaigns/{campaign_id}",
        json={"campaign_name": "Changed"},
        headers=coordinator_headers,
    )
    assert response.json()["error"] == "not_draft"


def test_build_members_applies_each_exclusion_rule(
    client: TestClient, db: Session, coordinator_headers: dict[str, str]
) -> None:
    eligible = add_patient(db)
    no_consent = add_patient(db, voice_consent=False)
    mail_only = add_patient(db, contact_preference=ContactPreference.MAIL)
    outside_program = add_patient(db, in_diabetes_program=False)
    other_gap = add_patient(db)
    for patient in (eligible, no_consent, mail_only, outside_program):
        add_gap(db, patient, "Eye")
    add_gap(db, other_gap, "A1c")

    campaign_id = create_campaign_via_api(client, coordinator_headers)
    counts = client.post(
        f"{API}/campaigns/{campaign_id}/build-members", headers=coordinator_headers
    ).json()
    assert counts == {"eligible": 1, "excluded": 2}

    members = client.get(
        f"{API}/campaigns/{campaign_id}/members", headers=coordinator_headers
    ).json()
    reasons = {member["patient_id"]: member["member_status"] for member in members}
    assert reasons == {
        eligible.patient_id: "not_contacted",
        no_consent.patient_id: "no_voice_consent",
        mail_only.patient_id: "contact_preference_mail",
    }


def test_build_members_twice_does_not_duplicate(
    client: TestClient, db: Session, coordinator_headers: dict[str, str]
) -> None:
    add_gap(db, add_patient(db))
    campaign_id = create_campaign_via_api(client, coordinator_headers)
    url = f"{API}/campaigns/{campaign_id}/build-members"
    client.post(url, headers=coordinator_headers)
    client.post(url, headers=coordinator_headers)
    members = client.get(
        f"{API}/campaigns/{campaign_id}/members", headers=coordinator_headers
    ).json()
    assert len(members) == 1
