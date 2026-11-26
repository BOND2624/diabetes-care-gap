"""Numbered patient MRNs and the date-of-birth check, for single adds and CSV imports."""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.database import utc_now
from app.outreach.patients import format_patient_id, next_patient_id
from tests.conftest import API, add_patient

CSV_HEADER = "first_name,phone_number,date_of_birth,zip_code\n"


def patient_body(date_of_birth: str) -> dict[str, str]:
    return {
        "first_name": "Maya",
        "phone_number": "+15550009999",
        "date_of_birth": date_of_birth,
        "zip_code": "10002",
    }


def import_csv(client: TestClient, headers: dict[str, str], rows: str) -> object:
    files = {"file": ("patients.csv", CSV_HEADER + rows, "text/csv")}
    return client.post(f"{API}/patients/import", files=files, headers=headers)


@pytest.mark.parametrize(
    ("number", "expected"),
    [(1, "MRN-001"), (42, "MRN-042"), (1234567, "MRN-1234567")],
)
def test_format_patient_id_is_an_mrn_padded_to_three_digits(number: int, expected: str) -> None:
    assert format_patient_id(number) == expected


def test_next_patient_id_empty_database_starts_at_one(db: Session) -> None:
    assert next_patient_id(db) == "MRN-001"


def test_next_patient_id_after_existing_continues_from_highest(db: Session) -> None:
    add_patient(db, patient_id="MRN-120")
    add_patient(db, patient_id="MRN-007")
    assert next_patient_id(db) == "MRN-121"


def test_next_patient_id_ignores_ids_without_a_number(db: Session) -> None:
    add_patient(db, patient_id="MRN-89d8425d893e")
    add_patient(db, patient_id="PT-009")  # an old-format id is not an MRN
    add_patient(db, patient_id="MRN-005")
    assert next_patient_id(db) == "MRN-006"


def test_create_patient_twice_gives_consecutive_ids(
    client: TestClient, coordinator_headers: dict[str, str]
) -> None:
    first = client.post(
        f"{API}/patients", json=patient_body("1960-02-03"), headers=coordinator_headers
    )
    second = client.post(
        f"{API}/patients", json=patient_body("1961-03-04"), headers=coordinator_headers
    )
    assert [first.json()["patient_id"], second.json()["patient_id"]] == [
        "MRN-001",
        "MRN-002",
    ]


def test_import_csv_numbers_each_row_in_order(
    client: TestClient, db: Session, coordinator_headers: dict[str, str]
) -> None:
    add_patient(db, patient_id="MRN-010")
    rows = "Asha,+15550200001,1958-04-11,10002\nRavi,+15550200002,1971-09-23,10003\n"
    response = import_csv(client, coordinator_headers, rows)
    assert response.json() == {"imported": 2}
    ids = [
        patient["patient_id"]
        for patient in client.get(f"{API}/patients", headers=coordinator_headers).json()["items"]
    ]
    assert ids == ["MRN-010", "MRN-011", "MRN-012"]


@pytest.mark.parametrize("days_from_today", [0, 1, 365])
def test_create_patient_birth_date_today_or_later_rejected(
    client: TestClient, coordinator_headers: dict[str, str], days_from_today: int
) -> None:
    birth_date = utc_now().date() + timedelta(days=days_from_today)
    response = client.post(
        f"{API}/patients", json=patient_body(birth_date.isoformat()), headers=coordinator_headers
    )
    assert response.status_code == 422
    assert response.json() == {
        "error": "invalid_date_of_birth",
        "message": "Date of birth must be before today",
    }


def test_create_patient_birth_date_over_120_years_ago_rejected(
    client: TestClient, coordinator_headers: dict[str, str]
) -> None:
    response = client.post(
        f"{API}/patients", json=patient_body("1890-01-01"), headers=coordinator_headers
    )
    assert response.status_code == 422
    assert response.json()["error"] == "invalid_date_of_birth"


def test_create_patient_birth_date_yesterday_accepted(
    client: TestClient, coordinator_headers: dict[str, str]
) -> None:
    yesterday = utc_now().date() - timedelta(days=1)
    response = client.post(
        f"{API}/patients", json=patient_body(yesterday.isoformat()), headers=coordinator_headers
    )
    assert response.status_code == 201


def test_rejected_patient_is_not_saved(
    client: TestClient, coordinator_headers: dict[str, str]
) -> None:
    tomorrow = utc_now().date() + timedelta(days=1)
    client.post(
        f"{API}/patients", json=patient_body(tomorrow.isoformat()), headers=coordinator_headers
    )
    listing = client.get(f"{API}/patients", headers=coordinator_headers).json()
    assert listing["total"] == 0


def test_import_csv_with_a_future_birth_date_saves_no_rows(
    client: TestClient, coordinator_headers: dict[str, str]
) -> None:
    future = (utc_now().date() + timedelta(days=30)).isoformat()
    rows = f"Asha,+15550200001,1958-04-11,10002\nRavi,+15550200002,{future},10003\n"
    response = import_csv(client, coordinator_headers, rows)
    assert response.status_code == 422
    listing = client.get(f"{API}/patients", headers=coordinator_headers).json()
    assert listing["total"] == 0


def test_seeded_patients_get_mrns() -> None:
    from app.outreach.pack import load_pack

    patients = load_pack().synthetic_patients()
    assert patients[0]["patient_id"] == "MRN-001"
    assert patients[-1]["patient_id"] == format_patient_id(len(patients))
    assert all(date(1900, 1, 1) < patient["date_of_birth"] < date.today() for patient in patients)
