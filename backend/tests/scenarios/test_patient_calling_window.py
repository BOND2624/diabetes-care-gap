"""A patient's own calling window: stored, validated, and obeyed when queueing and dialing."""

from datetime import date, datetime, time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.conversation.worker import process_job
from app.outreach.batches import queue_batch
from app.outreach.call_gates import outside_patient_window
from app.outreach.job_queue import InMemoryJobQueue, OutreachJob
from app.outreach.models import OutreachAttempt, Patient
from app.outreach.pack import load_pack
from app.outreach.seed import seed_patients
from tests.conftest import API
from tests.scenarios.test_saved_calls import FixedDialer

Headers = dict[str, str]
MORNING = (time(9, 0), time(12, 0))


def at(hour: int, minute: int = 0) -> datetime:
    """Today at that local clock time (the clock the calling windows use)."""
    return datetime.combine(date.today(), time(hour, minute)).astimezone()


def prefers_mornings(db: Session, running: dict[str, object]) -> Patient:
    patient: Patient = running["patient"]
    patient.calling_window_start, patient.calling_window_end = MORNING
    db.commit()
    return patient


def test_a_patient_without_a_window_can_be_called_any_time_the_campaign_allows(
    db: Session, running: dict[str, object]
) -> None:
    assert queue_batch(db, InMemoryJobQueue(), running["campaign_id"], at(20))["queued"] == 1


def test_the_batch_skips_a_patient_outside_their_window(
    db: Session, running: dict[str, object]
) -> None:
    prefers_mornings(db, running)
    result = queue_batch(db, InMemoryJobQueue(), running["campaign_id"], at(15))
    assert result == {"queued": 0, "skipped": {"outside_patient_calling_window": 1}}


def test_the_batch_queues_a_patient_inside_their_window(
    db: Session, running: dict[str, object]
) -> None:
    prefers_mornings(db, running)
    assert queue_batch(db, InMemoryJobQueue(), running["campaign_id"], at(10, 30))["queued"] == 1


def test_window_edges_are_inside() -> None:
    patient = Patient(calling_window_start=MORNING[0], calling_window_end=MORNING[1])
    assert not outside_patient_window(patient, at(9, 0))
    assert not outside_patient_window(patient, at(12, 0))
    assert outside_patient_window(patient, at(12, 1))
    assert outside_patient_window(patient, at(8, 59))


def test_the_worker_checks_the_window_again_before_dialing(
    db: Session, running: dict[str, object]
) -> None:
    """Queued at 11:55, picked up at 12:05: the window has closed, so nobody is dialed."""
    prefers_mornings(db, running)
    queue = InMemoryJobQueue()
    assert queue_batch(db, queue, running["campaign_id"], at(11, 55))["queued"] == 1
    job = queue.receive()
    assert job is not None
    assert process_job(db, job, load_pack(), FixedDialer("no_answer"), moment=at(12, 5)) is None
    assert db.scalar(select(func.count()).select_from(OutreachAttempt)) == 0


def test_the_worker_dials_inside_the_window(db: Session, running: dict[str, object]) -> None:
    prefers_mornings(db, running)
    job = OutreachJob(running["campaign_id"], running["member"].campaign_member_id, "token")
    attempt = process_job(db, job, load_pack(), FixedDialer("no_answer"), moment=at(10))
    assert attempt is not None


def create(client: TestClient, headers: Headers, **window: str) -> object:
    return client.post(
        f"{API}/patients",
        json={
            "first_name": "Maya",
            "phone_number": "+15550009999",
            "date_of_birth": "1965-02-03",
            "zip_code": "10002",
            **window,
        },
        headers=headers,
    )


def test_a_new_patient_keeps_their_window_and_it_is_read_back(
    client: TestClient, coordinator_headers: Headers
) -> None:
    created = create(
        client,
        coordinator_headers,
        calling_window_start="16:00",
        calling_window_end="20:00",
    )
    assert created.status_code == 201
    read = client.get(f"{API}/patients/{created.json()['patient_id']}", headers=coordinator_headers)
    assert read.json()["calling_window_start"] == "16:00:00"
    assert read.json()["calling_window_end"] == "20:00:00"


def test_a_new_patient_without_a_window_has_no_preference(
    client: TestClient, coordinator_headers: Headers
) -> None:
    body = create(client, coordinator_headers).json()
    assert body["calling_window_start"] is None and body["calling_window_end"] is None


@pytest.mark.parametrize(
    "window,error",
    [
        ({"calling_window_start": "09:00"}, "incomplete_calling_window"),
        ({"calling_window_end": "12:00"}, "incomplete_calling_window"),
        (
            {"calling_window_start": "18:00", "calling_window_end": "09:00"},
            "invalid_calling_window",
        ),
        (
            {"calling_window_start": "09:00", "calling_window_end": "09:00"},
            "invalid_calling_window",
        ),
    ],
)
def test_a_half_or_backwards_window_is_refused(
    client: TestClient, coordinator_headers: Headers, window: dict[str, str], error: str
) -> None:
    response = create(client, coordinator_headers, **window)
    assert response.status_code == 422
    assert response.json()["error"] == error


def test_csv_import_reads_the_window(
    client: TestClient, db: Session, coordinator_headers: Headers
) -> None:
    content = (
        "first_name,phone_number,date_of_birth,zip_code,calling_window_start,calling_window_end\n"
        "Sam,+15550000001,1970-01-02,10001,09:00,12:00\n"
        "Dana,+15550000002,1971-03-04,10002,,\n"
    )
    response = client.post(
        f"{API}/patients/import",
        files={"file": ("patients.csv", content, "text/csv")},
        headers=coordinator_headers,
    )
    assert response.json() == {"imported": 2}
    sam, dana = db.scalars(select(Patient).order_by(Patient.patient_id)).all()
    assert (sam.calling_window_start, sam.calling_window_end) == MORNING
    assert dana.calling_window_start is None and dana.calling_window_end is None


def test_synthetic_patients_have_each_kind_of_window_and_each_meets_a_calling_run(
    db: Session,
) -> None:
    seed_patients(db, load_pack())
    db.commit()
    windows = {
        (patient.calling_window_start, patient.calling_window_end)
        for patient in db.scalars(select(Patient))
    }
    assert (None, None) in windows
    timed = windows - {(None, None)}
    assert len(timed) == 3
    default_runs = (time(9, 0), time(13, 0), time(17, 0))
    for start, end in timed:
        assert any(start <= run <= end for run in default_runs), (start, end)
