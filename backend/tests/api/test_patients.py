from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.outreach.models import Patient
from tests.conftest import API, add_gap, add_patient


def test_patient_identifiers_masked_for_staff_only(
    client: TestClient,
    db: Session,
    staff_headers: dict[str, str],
    coordinator_headers: dict[str, str],
) -> None:
    patient = add_patient(db)
    url = f"{API}/patients/{patient.patient_id}"

    masked = client.get(url, headers=staff_headers).json()
    assert masked["phone_number"] == "***-***-1234"
    assert masked["date_of_birth"] == "****-**-**"

    full = client.get(url, headers=coordinator_headers).json()
    assert full["phone_number"] == "+15550001234"
    assert full["date_of_birth"] == "1960-05-17"


def test_patient_list_filters_by_language(
    client: TestClient, db: Session, staff_headers: dict[str, str]
) -> None:
    add_patient(db, preferred_language="en")
    spanish = add_patient(db, preferred_language="es")
    page = client.get(f"{API}/patients", params={"language": "es"}, headers=staff_headers).json()
    assert page["total"] == 1
    assert page["items"][0]["patient_id"] == spanish.patient_id


def test_import_csv_adds_patients(client: TestClient, coordinator_headers: dict[str, str]) -> None:
    content = (
        "first_name,phone_number,date_of_birth,zip_code,voice_consent\n"
        "Sam,+15550000001,1970-01-02,10001,true\n"
        "Dana,+15550000002,1971-03-04,10002,false\n"
    )
    response = client.post(
        f"{API}/patients/import",
        files={"file": ("patients.csv", content, "text/csv")},
        headers=coordinator_headers,
    )
    assert response.json() == {"imported": 2}


def test_import_csv_bad_row_reports_row_without_echoing_data(
    client: TestClient, coordinator_headers: dict[str, str]
) -> None:
    content = "first_name,phone_number,date_of_birth,zip_code\nSam,+1555,not-a-date,10001\n"
    response = client.post(
        f"{API}/patients/import",
        files={"file": ("patients.csv", content, "text/csv")},
        headers=coordinator_headers,
    )
    assert response.status_code == 422
    assert response.json()["message"] == "Row 2 is invalid"


def test_care_gap_status_can_be_changed(
    client: TestClient, db: Session, staff_coordinator_headers: dict[str, str]
) -> None:
    gap = add_gap(db, add_patient(db))
    response = client.patch(
        f"{API}/care-gaps/{gap.care_gap_id}",
        json={"status": "appointment_pending"},
        headers=staff_coordinator_headers,
    )
    assert response.json()["status"] == "appointment_pending"


def test_create_patient_generates_id_and_it_can_be_read_back(
    client: TestClient, coordinator_headers: dict[str, str]
) -> None:
    created = client.post(
        f"{API}/patients",
        json={
            "first_name": "Maya",
            "phone_number": "+15550009999",
            "date_of_birth": "1965-02-03",
            "zip_code": "10002",
            "voice_consent": True,
        },
        headers=coordinator_headers,
    )
    assert created.status_code == 201
    patient_id = created.json()["patient_id"]
    assert patient_id == "MRN-001"

    read_back = client.get(f"{API}/patients/{patient_id}", headers=coordinator_headers)
    assert read_back.json()["first_name"] == "Maya"


def test_staff_cannot_create_patient(client: TestClient, staff_headers: dict[str, str]) -> None:
    response = client.post(f"{API}/patients", json={}, headers=staff_headers)
    assert response.status_code == 403


def test_no_one_can_change_a_phone_number(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    """Patient details come from the source data, so not even the Admin can edit them."""
    patient = add_patient(db)
    response = client.patch(
        f"{API}/patients/{patient.patient_id}/phone",
        json={"phone_number": "+15550009876"},
        headers=admin_headers,
    )
    assert response.status_code in (404, 405)
    db.expire_all()
    assert db.get(Patient, patient.patient_id).phone_number == "+15550001234"


def test_patient_has_no_update_route(
    client: TestClient, db: Session, admin_headers: dict[str, str]
) -> None:
    patient = add_patient(db)
    response = client.patch(
        f"{API}/patients/{patient.patient_id}", json={"first_name": "X"}, headers=admin_headers
    )
    assert response.status_code == 405
    assert db.get(Patient, patient.patient_id).first_name == "Alex"
