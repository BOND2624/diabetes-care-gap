"""Every test gets a fresh in-memory database, seeded lookups and one user per role."""

import os

# Tests never reach Azure, whatever a local .env holds: the scripted engine answers, and the
# realtime-agent tests plug in a fake model themselves. Set before the app reads its settings.
os.environ["AGENT_ENGINE"] = "scripted"
# The call's time limit as the tests expect it (10 minutes, warning at 7), whatever a local .env
# sets for a demo (e.g. MAX_CALL_SECONDS=900).
os.environ["MAX_CALL_SECONDS"] = "600"
os.environ["CALL_WARNING_SECONDS"] = "420"

from collections.abc import Iterator
from datetime import date, time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.access.models  # noqa: F401  (registers the tables)
from app.access.models import AppUser
from app.core.database import Base, get_db, new_id
from app.core.security import create_token, hash_password
from app.main import app as fastapi_app
from app.outreach.enums import AppRole, CareGapStatus, ContactPreference, EligibilityStatus
from app.outreach.models import (
    AppointmentSlot,
    CampaignMember,
    Patient,
    PatientCareGap,
)
from app.outreach.pack import load_pack
from app.outreach.patients import next_patient_id
from app.outreach.seed import seed_lookups

API = "/api/v1"
TEST_PASSWORD = "correct-horse-battery"
# One hash for all users: bcrypt is slow on purpose and would dominate the test run.
PASSWORD_HASH = hash_password(TEST_PASSWORD)


@pytest.fixture(autouse=True)
def mail_outbox(tmp_path: object, monkeypatch: pytest.MonkeyPatch) -> object:
    """Emails to the Admin never leave a test (no SMTP) and land in a temporary outbox."""
    from app.core.config import get_settings

    settings = get_settings()
    outbox = tmp_path / "outbox"  # type: ignore[operator]
    monkeypatch.setattr(settings, "mail_outbox_dir", str(outbox))
    monkeypatch.setattr(settings, "smtp_host", "")
    monkeypatch.setattr(settings, "admin_alert_emails", "")
    return outbox


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "real_slot_limit: saving a campaign's patient list is capped by its free appointment slots",
    )


@pytest.fixture(autouse=True)
def unlimited_selection_slots(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Saving a campaign's list (create, edit, the Admin's Change patients) takes no more
    patients than free appointment slots. Most tests are about something else and set up no
    slots, so the cap is lifted for them; tests marked `real_slot_limit` check the real rule.
    Add Patients on a running campaign always uses the real capacity."""
    if request.node.get_closest_marker("real_slot_limit") is None:
        from app.api.routers import campaigns

        monkeypatch.setattr(campaigns, "_selection_capacity", lambda db, campaign: 10**6)


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    seed_lookups(session, load_pack())
    session.commit()
    yield session
    session.close()
    engine.dispose()


@pytest.fixture
def client(db: Session) -> Iterator[TestClient]:
    def use_test_session() -> Iterator[Session]:
        # Same contract as get_db: a failed request leaves nothing behind.
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise

    fastapi_app.dependency_overrides[get_db] = use_test_session
    yield TestClient(fastapi_app, raise_server_exceptions=False)
    fastapi_app.dependency_overrides.clear()


def add_user(db: Session, role: AppRole, must_change_password: bool = False) -> AppUser:
    user = AppUser(
        email=f"{role.value}-{new_id()[:8]}@example.com",
        full_name=role.value,
        role=role,
        password_hash=PASSWORD_HASH,
        must_change_password=must_change_password,
    )
    db.add(user)
    db.commit()
    return user


def auth_header(user: AppUser) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(user.user_id, user.role.value)}"}


@pytest.fixture
def admin_headers(db: Session) -> dict[str, str]:
    return auth_header(add_user(db, AppRole.ADMIN))


@pytest.fixture
def coordinator_headers(db: Session) -> dict[str, str]:
    """Plans and runs campaigns (Campaign Coordinator)."""
    return auth_header(add_user(db, AppRole.CAMPAIGN_COORDINATOR))


@pytest.fixture
def staff_coordinator_headers(db: Session) -> dict[str, str]:
    """Supervises the worklist, appointments and care-gap follow-up (Staff Coordinator)."""
    return auth_header(add_user(db, AppRole.STAFF_COORDINATOR))


@pytest.fixture
def campaign_coordinator_headers(db: Session) -> dict[str, str]:
    return auth_header(add_user(db, AppRole.CAMPAIGN_COORDINATOR))


@pytest.fixture
def staff_headers(db: Session) -> dict[str, str]:
    return auth_header(add_user(db, AppRole.STAFF))


def add_patient(db: Session, **overrides: object) -> Patient:
    values: dict[str, object] = {
        "patient_id": next_patient_id(db),
        "first_name": "Alex",
        "phone_number": "+15550001234",
        "date_of_birth": date(1960, 5, 17),
        "zip_code": "10001",
        "contact_preference": ContactPreference.VOICE,
        "in_diabetes_program": True,
    }
    patient = Patient(**(values | overrides))
    db.add(patient)
    db.commit()
    return patient


def add_gap(db: Session, patient: Patient, code: str = "Eye") -> PatientCareGap:
    gap = PatientCareGap(patient_id=patient.patient_id, care_gap_code=code)
    db.add(gap)
    db.commit()
    return gap


def add_member(db: Session, campaign_id: str, patient: Patient) -> CampaignMember:
    """The patient as an eligible member. Creating a campaign builds its member list already,
    so a patient who has the campaign's care gap may be a member before this runs."""
    db.expire_all()
    member = db.scalar(
        select(CampaignMember).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.patient_id == patient.patient_id,
        )
    )
    if member is None:
        member = CampaignMember(campaign_id=campaign_id, patient_id=patient.patient_id)
        db.add(member)
    member.eligibility_status = EligibilityStatus.ELIGIBLE
    db.commit()
    return member


def add_slot(db: Session, service: str = "eye_exam") -> AppointmentSlot:
    """A free slot far in the future at the one clinic, which offers every visit."""
    slot = AppointmentSlot(
        appointment_date=date(2030, 1, 10),
        start_time=time(10, 0),
        end_time=time(10, 30),
        provider_name="Dr. Chen",
        location="Northside Primary Care, 45 Oak Avenue",
        service=service,
    )
    db.add(slot)
    db.commit()
    return slot


def selectable_patient_ids(
    client: TestClient, headers: dict[str, str], gap_code: str
) -> list[str]:
    """Every patient the campaign form would let a coordinator tick for this care gap."""
    response = client.get(
        f"{API}/campaign-eligibility", params={"care_gap_code": gap_code}, headers=headers
    )
    assert response.status_code == 200, response.text
    return [row["patient_id"] for row in response.json() if row["selectable"]]


def create_campaign_via_api(
    client: TestClient,
    headers: dict[str, str],
    gap_codes: tuple[str, ...] = ("Eye",),
    patient_ids: list[str] | None = None,
) -> str:
    """A campaign needs at least one selected patient. By default every selectable patient is
    selected. When there is none yet (tests often add their patients after creating the
    campaign), a stand-in patient is selected and then taken out again, so the campaign starts
    with an empty list exactly as such tests expect."""
    starter = None
    if patient_ids is None:
        patient_ids = selectable_patient_ids(client, headers, gap_codes[0])
        if not patient_ids:
            starter = add_patient(_test_db(client), first_name="Starter")
            add_gap(_test_db(client), starter, gap_codes[0])
            patient_ids = [starter.patient_id]
    response = client.post(
        f"{API}/campaigns",
        json={
            "campaign_name": "Test campaign",
            "start_date": "2020-01-01",
            "end_date": "2099-12-31",
            "gap_codes": list(gap_codes),
            "calling_window_start": "00:00:00",
            "calling_window_end": "23:59:59",
            "patient_ids": patient_ids,
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    campaign_id = response.json()["campaign_id"]
    if starter is not None:
        db = _test_db(client)
        db.execute(
            delete(CampaignMember).where(
                CampaignMember.campaign_id == campaign_id,
                CampaignMember.patient_id == starter.patient_id,
            )
        )
        for gap in db.scalars(
            select(PatientCareGap).where(PatientCareGap.patient_id == starter.patient_id)
        ):
            gap.status = CareGapStatus.CLOSED
        db.commit()
    return campaign_id


def _test_db(client: TestClient) -> Session:
    """The session the test client's requests use (the `db` fixture's session)."""
    from app.core.database import get_db

    override = client.app.dependency_overrides[get_db]
    return override.__closure__[0].cell_contents  # use_test_session closes over `db`


def move_campaign_to_running(
    client: TestClient,
    campaign_id: str,
    coordinator: dict[str, str],
    admin: dict[str, str],
) -> None:
    assert client.post(f"{API}/campaigns/{campaign_id}/submit", headers=coordinator).is_success
    assert client.post(f"{API}/campaigns/{campaign_id}/approve", headers=admin).is_success
    assert client.post(f"{API}/campaigns/{campaign_id}/start", headers=coordinator).is_success
