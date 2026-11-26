from datetime import UTC, datetime

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.access.models import AuditEvent
from app.outreach.enums import CallResult
from app.outreach.models import CallOutcome, Conversation, OutreachAttempt
from tests.conftest import API, add_gap, add_member, add_patient, create_campaign_via_api

Headers = dict[str, str]


def add_call(
    db: Session, campaign_id: str, language: str, dialed_at: datetime, **patient: object
) -> OutreachAttempt:
    member = add_member(db, campaign_id, add_patient(db, preferred_language=language, **patient))
    attempt = OutreachAttempt(
        campaign_member_id=member.campaign_member_id,
        dialed_at=dialed_at,
        call_result=CallResult.CONNECTED,
    )
    db.add(attempt)
    db.commit()
    return attempt


def calls_made(client: TestClient, headers: Headers, **params: str) -> int:
    response = client.get(f"{API}/dashboard/summary", params=params, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["calls_made"]


def test_language_and_date_filters_narrow_the_calls(
    client: TestClient, db: Session, coordinator_headers: Headers
) -> None:
    campaign_id = create_campaign_via_api(client, coordinator_headers)
    add_call(db, campaign_id, "en", datetime(2026, 11, 1, 15, tzinfo=UTC))
    add_call(db, campaign_id, "es", datetime(2026, 11, 2, 15, tzinfo=UTC))
    add_call(db, campaign_id, "es", datetime(2026, 11, 5, 15, tzinfo=UTC))

    assert calls_made(client, coordinator_headers) == 3
    assert calls_made(client, coordinator_headers, language="es") == 2
    assert calls_made(client, coordinator_headers, date_from="2026-11-02") == 2
    assert calls_made(client, coordinator_headers, date_to="2026-11-02") == 2  # inclusive
    assert (
        calls_made(
            client, coordinator_headers, language="es", date_from="2026-11-01", date_to="2026-11-02"
        )
        == 1
    )


def test_trend_covers_exactly_the_chosen_days(
    client: TestClient, db: Session, coordinator_headers: Headers
) -> None:
    campaign_id = create_campaign_via_api(client, coordinator_headers)
    add_call(db, campaign_id, "en", datetime(2026, 11, 2, 15, tzinfo=UTC))
    days = client.get(
        f"{API}/dashboard/calls-per-day",
        params={"date_from": "2026-11-01", "date_to": "2026-11-03"},
        headers=coordinator_headers,
    ).json()
    assert [(day["date"], day["calls"]) for day in days] == [
        ("2026-11-01", 0),
        ("2026-11-02", 1),
        ("2026-11-03", 0),
    ]


def test_bad_date_ranges_are_refused(client: TestClient, staff_headers: Headers) -> None:
    backwards = client.get(
        f"{API}/dashboard/summary",
        params={"date_from": "2026-11-05", "date_to": "2026-11-01"},
        headers=staff_headers,
    )
    assert backwards.json()["error"] == "invalid_date_range"
    too_long = client.get(
        f"{API}/dashboard/calls-per-day",
        params={"date_from": "2026-01-01", "date_to": "2026-12-31"},
        headers=staff_headers,
    )
    assert too_long.json()["error"] == "date_range_too_long"


def test_csv_export_lists_filtered_calls_without_contact_details(
    client: TestClient, db: Session, coordinator_headers: Headers, staff_headers: Headers
) -> None:
    campaign_id = create_campaign_via_api(client, coordinator_headers)
    kept = add_call(db, campaign_id, "es", datetime(2026, 11, 2, 15, tzinfo=UTC))
    add_call(db, campaign_id, "en", datetime(2026, 11, 2, 16, tzinfo=UTC))
    db.add(CallOutcome(attempt_id=kept.attempt_id, outcome_code="APPT_BOOKED", is_primary=True))
    db.commit()

    response = client.get(
        f"{API}/dashboard/export/calls.csv", params={"language": "es"}, headers=staff_headers
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "calls.csv" in response.headers["content-disposition"]
    lines = response.text.strip().splitlines()
    assert lines[0].startswith("dialed_at_utc,campaign,patient_id,language")
    assert len(lines) == 2
    assert ",es,connected," in lines[1]
    assert "Appointment booked" in lines[1]
    assert "+1555" not in response.text and "1960" not in response.text

    event = db.scalars(select(AuditEvent).where(AuditEvent.action_type == "report.export")).one()
    assert event.change_description == "1 calls (language=es)"


def test_csv_export_keeps_cells_from_running_as_formulas(
    client: TestClient, db: Session, coordinator_headers: Headers
) -> None:
    patient = add_patient(db)
    add_gap(db, patient, "Eye")
    response = client.post(
        f"{API}/campaigns",
        json={
            "campaign_name": "=HYPERLINK(1)",
            "start_date": "2020-01-01",
            "end_date": "2099-12-31",
            "gap_codes": ["Eye"],
            "patient_ids": [patient.patient_id],
        },
        headers=coordinator_headers,
    )
    add_call(db, response.json()["campaign_id"], "en", datetime(2026, 11, 2, 15, tzinfo=UTC))
    text = client.get(f"{API}/dashboard/export/calls.csv", headers=coordinator_headers).text
    assert ",'=HYPERLINK(1)," in text


def test_dashboard_empty_database_returns_zeros(
    client: TestClient, staff_headers: dict[str, str]
) -> None:
    summary = client.get(f"{API}/dashboard/summary", headers=staff_headers).json()
    assert summary["calls_made"] == 0
    assert summary["connect_rate"] == 0.0
    performance = client.get(f"{API}/dashboard/ai-performance", headers=staff_headers).json()
    assert performance["safety_pass_rate"] is None


def test_safety_rate_stays_empty_until_a_conversation_is_scored(
    client: TestClient, db: Session, coordinator_headers: dict[str, str]
) -> None:
    campaign_id = create_campaign_via_api(client, coordinator_headers)
    member = add_member(db, campaign_id, add_patient(db))
    attempt = OutreachAttempt(campaign_member_id=member.campaign_member_id)
    db.add(attempt)
    db.flush()
    db.add(Conversation(attempt_id=attempt.attempt_id))
    db.commit()

    url = f"{API}/dashboard/ai-performance"
    performance = client.get(url, headers=coordinator_headers).json()
    assert performance["conversations"] == 1
    assert performance["safety_pass_rate"] is None


def test_gaps_by_type_counts_only_the_campaign_gaps(
    client: TestClient, db: Session, coordinator_headers: dict[str, str]
) -> None:
    patient = add_patient(db)
    add_gap(db, patient, "Eye")
    add_gap(db, patient, "A1c")
    campaign_id = create_campaign_via_api(client, coordinator_headers, ("Eye",))
    add_member(db, campaign_id, patient)

    summary = client.get(
        f"{API}/dashboard/summary",
        params={"campaign_id": campaign_id},
        headers=coordinator_headers,
    ).json()
    assert summary["gaps_by_type"] == {"Eye": 1}
