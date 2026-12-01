"""The agent call planner: how one agent's 10-minute slots are shared between campaigns.

Each test is a scenario from docs/agent-call-planner.md. The agent calls 09:00-12:00 here
(18 slots a day, at most 6 an hour), so the reserve is 4 slots and first calls get 14 a day.
"""

from collections import Counter
from datetime import UTC, date, datetime, time, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.access.roles import AppRole
from app.access.system_settings import put_settings
from app.core.database import as_utc
from app.jobs import run_agent_calls
from app.outreach.call_planner import (
    PREVIEW_ID,
    CallPlan,
    PlanCampaign,
    PlannedKind,
    agent_plan,
    campaign_plan,
    preview_plan,
)
from app.outreach.enums import (
    CallResult,
    CampaignStatus,
    OutcomeStatus,
    WorkflowStatus,
    WorklistItemType,
)
from app.outreach.models import (
    Campaign,
    CampaignCareGap,
    CampaignMember,
    OutreachAttempt,
    Patient,
)
from app.outreach.worklist import create_item
from tests.conftest import API, add_gap, add_member, add_patient, add_user

FIRST_CALL_ROOM = 14  # 18 slots a day less the reserve of 4


def next_monday() -> date:
    day = date.today() + timedelta(days=7)
    return day - timedelta(days=day.weekday())


MONDAY = next_monday()
NOW = datetime.combine(MONDAY, time(8, 30)).astimezone()


def workday(n: int) -> date:
    """The n-th working day from MONDAY (0 = MONDAY)."""
    day = MONDAY
    while n:
        day += timedelta(days=1)
        if day.weekday() < 5:
            n -= 1
    return day


@pytest.fixture(autouse=True)
def morning_calls(db: Session) -> None:
    admin = add_user(db, AppRole.ADMIN)
    put_settings(
        db,
        admin.user_id,
        {
            "calling_window_start": "09:00",
            "calling_window_end": "12:00",
            "agent_calls_per_hour": "6",
            "retry_spacing_hours": "24",
        },
    )
    db.commit()


def campaign(
    db: Session,
    patients: int,
    start: date = MONDAY,
    end: date | None = None,
    window: tuple[time, time] = (time(9), time(12)),
    daily_limit: int = 100,
    status: CampaignStatus = CampaignStatus.RUNNING,
    name: str = "Campaign",
) -> tuple[str, list[CampaignMember]]:
    owner = add_user(db, AppRole.CAMPAIGN_COORDINATOR)
    row = Campaign(
        campaign_name=name,
        start_date=start,
        end_date=end or start + timedelta(days=27),
        calling_window_start=window[0],
        calling_window_end=window[1],
        max_attempts=3,
        daily_call_limit=daily_limit,
        status=status,
        created_by=owner.user_id,
    )
    db.add(row)
    db.flush()
    db.add(CampaignCareGap(campaign_id=row.campaign_id, care_gap_code="Eye"))
    db.commit()
    members = []
    for _ in range(patients):
        patient = add_patient(db)
        add_gap(db, patient)
        members.append(add_member(db, row.campaign_id, patient))
    return row.campaign_id, members


def per_day(plan: CallPlan, campaign_id: str, kind: PlannedKind | None = None) -> Counter[date]:
    return Counter(
        call.slot.astimezone().date()
        for call in plan.calls
        if call.campaign_id == campaign_id and (kind is None or call.kind is kind)
    )


def assert_one_call_per_slot(plan: CallPlan) -> None:
    slots = [call.slot for call in plan.calls]
    assert len(slots) == len(set(slots))
    hours = Counter(slot.astimezone().replace(minute=0) for slot in slots)
    assert max(hours.values(), default=0) <= 6


def test_1_one_campaign_gets_every_free_slot_but_the_reserve(db: Session) -> None:
    a, _ = campaign(db, 30)
    plan = agent_plan(db, NOW)
    assert per_day(plan, a)[workday(0)] == FIRST_CALL_ROOM
    assert per_day(plan, a)[workday(1)] == FIRST_CALL_ROOM
    assert per_day(plan, a)[workday(2)] == 2
    assert plan.reserve_per_day[MONDAY] == 4
    assert_one_call_per_slot(plan)


def test_2_a_second_campaign_gets_its_share_and_the_first_campaign_moves_over(
    db: Session,
) -> None:
    a, _ = campaign(db, 30, end=workday(9), name="A")
    alone = per_day(agent_plan(db, NOW), a)[MONDAY]
    b, _ = campaign(db, 10, end=workday(9), name="B")
    plan = agent_plan(db, NOW)
    shared_a, shared_b = per_day(plan, a)[MONDAY], per_day(plan, b)[MONDAY]
    assert alone == FIRST_CALL_ROOM
    assert shared_a + shared_b == FIRST_CALL_ROOM
    assert shared_b > 0 and shared_a < alone
    assert shared_a > shared_b  # three times the patients, the same days: a bigger share
    assert_one_call_per_slot(plan)


def test_3_the_campaign_ending_sooner_gets_the_bigger_share(db: Session) -> None:
    long, _ = campaign(db, 20, end=workday(19), name="Long")
    short, _ = campaign(db, 20, end=workday(1), name="Short")
    plan = agent_plan(db, NOW)
    assert per_day(plan, short)[MONDAY] > per_day(plan, long)[MONDAY]
    # Both still fit: the short one in its two days, the long one later.
    assert plan.unplaced[short] == 0 and plan.unplaced[long] == 0


def test_4_two_campaigns_of_different_sizes_finish_about_together(db: Session) -> None:
    big, _ = campaign(db, 40, end=workday(19), name="Big")
    small, _ = campaign(db, 10, end=workday(19), name="Small")
    plan = agent_plan(db, NOW)
    last_big = max(per_day(plan, big))
    last_small = max(per_day(plan, small))
    assert abs((last_big - last_small).days) <= 1


def test_5_a_campaign_starting_later_takes_no_slot_before_its_start(db: Session) -> None:
    now_running, _ = campaign(db, 40, name="Now")
    later, _ = campaign(db, 10, start=workday(2), name="Later")
    plan = agent_plan(db, NOW)
    assert min(per_day(plan, later)) == workday(2)
    assert per_day(plan, now_running)[MONDAY] == FIRST_CALL_ROOM
    assert per_day(plan, later)[workday(2)] > 0


def test_6_a_morning_only_campaign_gets_the_morning_slots(db: Session) -> None:
    morning, _ = campaign(db, 6, window=(time(9), time(10)), name="Morning")
    all_day, _ = campaign(db, 30, name="All day")
    plan = agent_plan(db, NOW)
    mornings = [c.slot.astimezone().time() for c in plan.calls if c.campaign_id == morning]
    assert len(mornings) == 6 and all(time(9) <= t < time(10) for t in mornings)
    # Shares follow urgency (the all-day campaign has five times the patients), and the morning
    # campaign still gets its share of Monday although the other could fill the morning alone.
    assert 0 < per_day(plan, morning)[MONDAY] < per_day(plan, all_day)[MONDAY]
    assert per_day(plan, morning)[MONDAY] + per_day(plan, all_day)[MONDAY] == FIRST_CALL_ROOM
    assert_one_call_per_slot(plan)


def test_7_a_patient_with_their_own_hours_is_called_inside_them(db: Session) -> None:
    a, members = campaign(db, 3)
    patient = db.get(Patient, members[0].patient_id)
    patient.calling_window_start, patient.calling_window_end = time(11, 30), time(12)
    db.commit()
    plan = agent_plan(db, NOW)
    call = plan.for_member(members[0].campaign_member_id)
    assert call is not None and time(11, 30) <= call.slot.astimezone().time() < time(12)


def test_8_a_campaigns_daily_call_limit_is_kept_and_the_rest_goes_to_the_others(
    db: Session,
) -> None:
    limited, _ = campaign(db, 20, daily_limit=3, name="Limited")
    other, _ = campaign(db, 20, name="Other")
    plan = agent_plan(db, NOW)
    assert per_day(plan, limited)[MONDAY] == 3
    assert per_day(plan, other)[MONDAY] == FIRST_CALL_ROOM - 3


def test_10_a_callback_the_patient_chose_takes_its_slot_and_the_planned_call_moves(
    db: Session,
) -> None:
    a, members = campaign(db, 20)
    first = agent_plan(db, NOW)
    taken = first.calls[0].slot  # 09:00, planned for someone
    asked = create_item(
        db, None, members[-1].campaign_member_id, WorklistItemType.CALLBACK, "Call me at nine"
    )
    asked.callback_at = taken
    db.commit()
    plan = agent_plan(db, NOW)
    assert taken not in [c.slot for c in plan.calls]  # the callback has it now
    assert plan.for_member(members[-1].campaign_member_id) is None  # called at the callback
    assert plan.callbacks[MONDAY][a] == 1
    assert_one_call_per_slot(plan)


def unanswered(db: Session, member: CampaignMember, at: datetime) -> None:
    db.add(
        OutreachAttempt(
            campaign_member_id=member.campaign_member_id,
            dialed_at=at.astimezone(UTC),
            call_result=CallResult.NO_ANSWER,
            outcome_status=OutcomeStatus.UNREACHABLE,
        )
    )
    db.commit()


def test_12_an_unanswered_call_gets_a_retry_after_the_spacing_before_new_first_calls(
    db: Session,
) -> None:
    a, members = campaign(db, 30)
    friday = MONDAY - timedelta(days=3)
    unanswered(db, members[-1], datetime.combine(friday, time(11, 50)).astimezone())
    plan = agent_plan(db, NOW)
    retry = plan.for_member(members[-1].campaign_member_id)
    assert retry is not None and retry.kind is PlannedKind.RETRY
    assert retry.slot == plan.calls[0].slot  # the first call of the day
    # Spacing not passed yet: the retry waits for the day after.
    unanswered(db, members[0], NOW - timedelta(hours=1))
    later = agent_plan(db, NOW).for_member(members[0].campaign_member_id)
    assert later is not None and later.slot.astimezone().date() == workday(1)


def test_13_a_failed_identity_check_waits_24_hours_whatever_the_spacing(db: Session) -> None:
    admin = add_user(db, AppRole.ADMIN)
    put_settings(db, admin.user_id, {"retry_spacing_hours": "0"})
    a, members = campaign(db, 2)
    db.add(
        OutreachAttempt(
            campaign_member_id=members[0].campaign_member_id,
            dialed_at=(NOW - timedelta(hours=1)).astimezone(UTC),
            call_result=CallResult.CONNECTED,
            outcome_status=OutcomeStatus.VERIFICATION_FAILED,
        )
    )
    db.commit()
    call = agent_plan(db, NOW).for_member(members[0].campaign_member_id)
    assert call is not None and as_utc(call.slot) >= as_utc(NOW) + timedelta(hours=23)


def test_14_15_paused_removed_or_done_patients_are_not_planned(db: Session) -> None:
    a, members = campaign(db, 4)
    members[0].workflow_status = WorkflowStatus.PAUSED
    db.delete(members[1])
    for _ in range(3):
        unanswered(db, members[2], NOW - timedelta(days=3))
    db.commit()
    plan = agent_plan(db, NOW)
    planned = {c.campaign_member_id for c in plan.calls}
    assert planned == {members[3].campaign_member_id}


def test_16_17_patients_added_join_and_a_completed_campaign_frees_its_slots(
    db: Session,
) -> None:
    a, _ = campaign(db, 10, name="A")
    b, _ = campaign(db, 10, name="B")
    before = per_day(agent_plan(db, NOW), b)[MONDAY]
    for _ in range(10):
        patient = add_patient(db)
        add_gap(db, patient)
        add_member(db, b, patient)
    grown = per_day(agent_plan(db, NOW), b)[MONDAY]
    assert grown > before
    db.get(Campaign, a).status = CampaignStatus.COMPLETED
    db.commit()
    plan = agent_plan(db, NOW)
    assert per_day(plan, a) == Counter()
    assert per_day(plan, b)[MONDAY] == FIRST_CALL_ROOM


def test_18_a_call_the_job_did_not_make_is_planned_again_never_piled_up(db: Session) -> None:
    a, members = campaign(db, 3)
    late = datetime.combine(MONDAY, time(10, 5)).astimezone()  # 09:00-10:00 never ran
    plan = agent_plan(db, late)
    assert [c.slot.astimezone().time() for c in plan.calls] == [
        time(10, 0),
        time(10, 10),
        time(10, 20),
    ]
    assert len(plan.due(late)) == 1


def test_19_too_many_patients_shows_how_many_wont_fit_and_the_last_day_uses_the_reserve(
    db: Session,
) -> None:
    a, _ = campaign(db, 40, end=workday(1))
    plan = agent_plan(db, NOW)
    assert per_day(plan, a)[MONDAY] == FIRST_CALL_ROOM
    assert per_day(plan, a)[workday(1)] == 18  # the last day: the reserve is released
    assert plan.unplaced[a] == 40 - FIRST_CALL_ROOM - 18


def test_22_a_weekend_has_no_calls(db: Session) -> None:
    a, _ = campaign(db, 40)
    saturday = datetime.combine(MONDAY - timedelta(days=2), time(9, 30)).astimezone()
    plan = agent_plan(db, saturday)
    assert min(c.slot.astimezone().date() for c in plan.calls) == MONDAY


def test_23_the_form_preview_shares_with_the_running_campaigns(db: Session) -> None:
    running, _ = campaign(db, 30, end=workday(9), name="Running")
    new = PlanCampaign(PREVIEW_ID, MONDAY, workday(9), time(9), time(12), 100, 3)
    plan = preview_plan(db, new, 10, NOW)
    assert per_day(plan, PREVIEW_ID)[MONDAY] > 0
    assert per_day(plan, running)[MONDAY] + per_day(plan, PREVIEW_ID)[MONDAY] == FIRST_CALL_ROOM
    # Nothing is saved: the running campaign's own plan is unchanged.
    assert per_day(agent_plan(db, NOW), running)[MONDAY] == FIRST_CALL_ROOM


def test_24_a_draft_is_planned_as_if_approved_without_changing_the_running_plan(
    db: Session,
) -> None:
    running, _ = campaign(db, 30, name="Running")
    draft, _ = campaign(db, 10, status=CampaignStatus.SUBMITTED, name="Draft")
    plan = campaign_plan(db, db.get(Campaign, draft), NOW)
    assert per_day(plan, draft)[MONDAY] > 0
    assert per_day(agent_plan(db, NOW), draft) == Counter()


def test_the_calling_job_makes_the_call_planned_for_the_slot_under_way(db: Session) -> None:
    a, members = campaign(db, 1, name="A")
    b, _ = campaign(db, 5, name="B")
    at = datetime.combine(MONDAY, time(9, 0, 30)).astimezone()
    planned = agent_plan(db, at).due(at)
    assert len(planned) == 1
    result = run_agent_calls(db, at)
    db.commit()
    assert result["queued"] == 1
    attempt = db.query(OutreachAttempt).one()
    assert attempt.campaign_member_id == planned[0].campaign_member_id


def test_the_campaign_page_and_the_form_get_the_plan(
    client: TestClient, db: Session, coordinator_headers: dict[str, str]
) -> None:
    a, _ = campaign(db, 5, name="Running A")
    response = client.get(f"{API}/campaigns/{a}/call-plan", headers=coordinator_headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["patients_to_call"] == 5
    assert body["planned"] == 5 and body["wont_fit"] == 0
    assert len(body["days"]) == 14
    assert len(body["upcoming"]) == 5 and body["upcoming"][0]["patient_id"]

    preview = client.get(
        f"{API}/campaign-call-plan",
        params={
            "start_date": MONDAY.isoformat(),
            "end_date": workday(4).isoformat(),
            "patients": 8,
        },
        headers=coordinator_headers,
    )
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["patients_to_call"] == 8
    assert [s["campaign_name"] for s in body["sharing_with"]] == ["Running A"]
    bad = client.get(
        f"{API}/campaign-call-plan",
        params={"start_date": "2030-01-10", "end_date": "2030-01-01", "patients": 1},
        headers=coordinator_headers,
    )
    assert bad.status_code == 422


def test_the_campaign_view_shows_each_slot_and_the_past_days_with_the_time_no_call_was_made(
    db: Session,
) -> None:
    from app.reporting.call_plan import campaign_view

    a, members = campaign(db, 3, start=MONDAY - timedelta(days=7))
    friday = MONDAY - timedelta(days=3)
    unanswered(db, members[0], datetime.combine(friday, time(10, 0)).astimezone())
    view = campaign_view(db, campaign_plan(db, db.get(Campaign, a), NOW), a, 5)
    past = [day for day in view.days if day.is_past]
    assert [day.day for day in past] == [MONDAY - timedelta(days=n) for n in (7, 6, 5, 4, 3)]
    last = past[-1]
    assert last.states.count("made") == 1 and last.states[6] == "made"  # 10:00
    assert last.missed == 17  # every other slot passed with no call
    today = next(day for day in view.days if day.day == MONDAY)
    assert today.missed == 0 and today.states[:2] == ["retry", "first"]
    assert len(today.states) == today.slots == 18
