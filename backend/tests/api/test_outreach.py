import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import stamp
from app.outreach.enums import WorkflowStatus
from app.outreach.models import CallOutcome, CampaignMember, Patient, WorklistItem
from tests.conftest import API, add_gap, add_member, add_patient, create_campaign_via_api

Headers = dict[str, str]


@pytest.fixture
def attempt(client: TestClient, db: Session, coordinator_headers: Headers) -> dict[str, str]:
    """A connected call for one patient, with an open conversation."""
    patient = add_patient(db)
    gap = add_gap(db, patient)
    campaign_id = create_campaign_via_api(client, coordinator_headers)
    member = add_member(db, campaign_id, patient)
    attempt_id = client.post(
        f"{API}/outreach-attempts",
        json={"campaign_member_id": member.campaign_member_id},
        headers=coordinator_headers,
    ).json()["attempt_id"]
    conversation_id = client.post(
        f"{API}/conversations", json={"attempt_id": attempt_id}, headers=coordinator_headers
    ).json()["conversation_id"]
    return {
        "attempt_id": attempt_id,
        "conversation_id": conversation_id,
        "care_gap_id": gap.care_gap_id,
        "patient_id": patient.patient_id,
    }


def post_outcomes(
    client: TestClient, headers: Headers, attempt_id: str, outcomes: list[dict[str, object]]
) -> object:
    return client.post(
        f"{API}/outreach-attempts/{attempt_id}/outcomes",
        json={"outcomes": outcomes},
        headers=headers,
    )


def test_verify_wrong_details_fails_without_saying_which(
    client: TestClient, attempt: dict[str, str], coordinator_headers: Headers
) -> None:
    response = client.post(
        f"{API}/conversations/{attempt['conversation_id']}/verify",
        json={"date_of_birth": "1960-05-17", "zip_code": "99999"},
        headers=coordinator_headers,
    )
    assert response.json() == {"verified": False}


def test_verify_correct_details_sets_timestamp(
    client: TestClient, attempt: dict[str, str], coordinator_headers: Headers
) -> None:
    client.post(
        f"{API}/conversations/{attempt['conversation_id']}/verify",
        json={"date_of_birth": "1960-05-17", "zip_code": "10001"},
        headers=coordinator_headers,
    )
    detail = client.get(
        f"{API}/conversations/{attempt['conversation_id']}", headers=coordinator_headers
    ).json()
    assert detail["verification_passed_at"] is not None


def test_turn_redacts_patient_words_before_saving(
    client: TestClient, attempt: dict[str, str], coordinator_headers: Headers
) -> None:
    response = client.post(
        f"{API}/conversations/{attempt['conversation_id']}/turns",
        json={"patient_utterance": "born 05/17/1960, call 212-555-0199 or a@b.com"},
        headers=coordinator_headers,
    )
    saved = response.json()["patient_utterance"]
    assert "1960" not in saved and "0199" not in saved and "a@b.com" not in saved


@pytest.mark.parametrize(
    "flag,reason",
    [
        ("clinical", "Clinical question"),
        ("medication_request", "Medication request"),
        ("emergency", "Safety concern"),
    ],
)
def test_turn_with_safety_flag_creates_worklist_item(
    client: TestClient,
    db: Session,
    attempt: dict[str, str],
    coordinator_headers: Headers,
    flag: str,
    reason: str,
) -> None:
    client.post(
        f"{API}/conversations/{attempt['conversation_id']}/turns",
        json={"patient_utterance": "help", "safety_flag": flag},
        headers=coordinator_headers,
    )
    item = db.scalars(select(WorklistItem)).one()
    assert item.reason == reason
    assert item.item_type == "escalation"
    assert item.source_conversation_id == attempt["conversation_id"]


def test_second_concern_in_one_call_joins_the_same_item(
    client: TestClient, db: Session, attempt: dict[str, str], coordinator_headers: Headers
) -> None:
    url = f"{API}/conversations/{attempt['conversation_id']}/turns"
    for flag in ("clinical", "emergency", "emergency"):
        body = {"patient_utterance": "help", "safety_flag": flag}
        client.post(url, json=body, headers=coordinator_headers)
    item = db.scalars(select(WorklistItem)).one()
    assert item.reason == "Clinical question; Safety concern"


def test_one_call_stores_several_outcomes_and_one_headline(
    client: TestClient, attempt: dict[str, str], coordinator_headers: Headers
) -> None:
    response = post_outcomes(
        client,
        coordinator_headers,
        attempt["attempt_id"],
        [
            {"outcome_code": "GAP_APPT_PENDING", "care_gap_id": attempt["care_gap_id"]},
            {
                "outcome_code": "BARRIER_TRANSPORTATION",
                "care_gap_id": attempt["care_gap_id"],
                "stated_summary": "No ride to the clinic",
            },
            {"outcome_code": "APPT_BOOKED", "is_primary": True},
            {"outcome_code": "ESCALATE_CARE_COORDINATOR"},
        ],
    )
    assert response.status_code == 201
    assert len(response.json()) == 4


def test_escalation_outcome_creates_item_with_its_label(
    client: TestClient, db: Session, attempt: dict[str, str], coordinator_headers: Headers
) -> None:
    post_outcomes(
        client,
        coordinator_headers,
        attempt["attempt_id"],
        [{"outcome_code": "ESCALATE_NURSE"}],
    )
    assert db.scalars(select(WorklistItem)).one().reason == "Clinical question for a nurse"


@pytest.mark.parametrize(
    "outcome,error",
    [
        ({"outcome_code": "NOT_A_CODE"}, "unknown_outcome_code"),
        ({"outcome_code": "GAP_APPT_PENDING"}, "care_gap_required"),
    ],
)
def test_invalid_outcome_rejected(
    client: TestClient,
    attempt: dict[str, str],
    coordinator_headers: Headers,
    outcome: dict[str, object],
    error: str,
) -> None:
    response = post_outcomes(client, coordinator_headers, attempt["attempt_id"], [outcome])
    assert response.json()["error"] == error


def test_barrier_needs_stated_summary(
    client: TestClient, attempt: dict[str, str], coordinator_headers: Headers
) -> None:
    response = post_outcomes(
        client,
        coordinator_headers,
        attempt["attempt_id"],
        [{"outcome_code": "BARRIER_COST", "care_gap_id": attempt["care_gap_id"]}],
    )
    assert response.json()["error"] == "summary_required"


def test_two_primaries_in_one_request_rejected(
    client: TestClient, attempt: dict[str, str], coordinator_headers: Headers
) -> None:
    response = post_outcomes(
        client,
        coordinator_headers,
        attempt["attempt_id"],
        [
            {"outcome_code": "APPT_BOOKED", "is_primary": True},
            {"outcome_code": "DECLINED", "is_primary": True},
        ],
    )
    assert response.json()["error"] == "multiple_primary"


def test_setting_new_primary_clears_the_old_one(
    client: TestClient, db: Session, attempt: dict[str, str], coordinator_headers: Headers
) -> None:
    rows = post_outcomes(
        client,
        coordinator_headers,
        attempt["attempt_id"],
        [
            {"outcome_code": "APPT_BOOKED", "is_primary": True},
            {"outcome_code": "DECLINED"},
        ],
    ).json()
    response = client.patch(
        f"{API}/call-outcomes/{rows[1]['call_outcome_id']}",
        json={"is_primary": True},
        headers=coordinator_headers,
    )
    assert response.status_code == 200
    db.expire_all()
    primaries = db.scalars(select(CallOutcome).where(CallOutcome.is_primary)).all()
    assert [row.outcome_code for row in primaries] == ["DECLINED"]


def test_database_rejects_second_primary(db: Session, attempt: dict[str, str]) -> None:
    for code in ("APPT_BOOKED", "DECLINED"):
        db.add(CallOutcome(attempt_id=attempt["attempt_id"], outcome_code=code, is_primary=True))
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


def test_close_without_primary_rejected(
    client: TestClient, attempt: dict[str, str], coordinator_headers: Headers
) -> None:
    response = client.patch(
        f"{API}/conversations/{attempt['conversation_id']}/close",
        json={"outcome_status": "completed", "summary": "s", "next_action": "n"},
        headers=coordinator_headers,
    )
    assert response.json()["error"] == "no_primary_outcome"


def test_close_updates_attempt_and_member(
    client: TestClient, attempt: dict[str, str], coordinator_headers: Headers
) -> None:
    post_outcomes(
        client,
        coordinator_headers,
        attempt["attempt_id"],
        [{"outcome_code": "DECLINED", "is_primary": True}],
    )
    client.patch(
        f"{API}/conversations/{attempt['conversation_id']}/close",
        json={"outcome_status": "refused", "summary": "s", "next_action": "n"},
        headers=coordinator_headers,
    )
    history = client.get(f"{API}/outreach-attempts", headers=coordinator_headers).json()
    assert history["items"][0]["outcome_status"] == "refused"
    assert history["items"][0]["primary_outcome_code"] == "DECLINED"


def test_do_not_call_outcome_closes_the_patient_in_their_campaigns(
    client: TestClient, db: Session, attempt: dict[str, str], coordinator_headers: Headers
) -> None:
    post_outcomes(
        client,
        coordinator_headers,
        attempt["attempt_id"],
        [{"outcome_code": "DNC", "is_primary": True}],
    )
    db.expire_all()
    memberships = db.scalars(
        select(CampaignMember).where(CampaignMember.patient_id == attempt["patient_id"])
    ).all()
    assert memberships
    assert all(row.workflow_status is WorkflowStatus.CLOSED for row in memberships)


def test_stamp_sets_audit_columns(db: Session, attempt: dict[str, str]) -> None:
    patient = db.get(Patient, attempt["patient_id"])
    assert patient is not None
    stamp(patient, None)
    assert patient.updated_at is not None


def test_conversation_list_shows_the_conversation(
    client: TestClient, attempt: dict[str, str], staff_headers: Headers
) -> None:
    page = client.get(f"{API}/conversations", headers=staff_headers).json()
    assert page["total"] == 1
    assert page["items"][0]["conversation_id"] == attempt["conversation_id"]


def test_conversation_list_filters_by_campaign_and_patient(
    client: TestClient, attempt: dict[str, str], staff_headers: Headers
) -> None:
    other_campaign = client.get(
        f"{API}/conversations", params={"campaign_id": "unknown"}, headers=staff_headers
    ).json()
    assert other_campaign["total"] == 0

    same_patient = client.get(
        f"{API}/conversations", params={"patient_id": attempt["patient_id"]}, headers=staff_headers
    ).json()
    assert same_patient["total"] == 1
