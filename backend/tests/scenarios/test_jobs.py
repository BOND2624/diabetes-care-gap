"""The daily calling job, the nightly job, and when the scheduler runs them."""

from datetime import date, datetime, time, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.access.models import AuditEvent
from app.jobs import (
    DAILY_CALLS,
    NIGHTLY_CLOSURE,
    is_due,
    last_run_at,
    parse_run_times,
    run_daily_calls,
    run_nightly_job,
    scheduled_jobs,
)
from app.outreach.models import OutreachAttempt


def weekday_morning() -> datetime:
    """Inside the Settings calling window (08:00-21:00) on a working day, whenever the tests run:
    the agent call planner only plans calls there."""
    day = date.today() + timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return datetime.combine(day, time(10, 0)).astimezone()


def test_daily_job_calls_every_running_campaign_and_logs_the_run(
    db: Session, running: dict[str, object]
) -> None:
    result = run_daily_calls(db, weekday_morning())
    db.commit()
    assert result == {
        "campaigns": 1,
        "callbacks": 0,
        "queued": 1,
        "processed": 1,
        "reminders_sent": 0,
        "reminders_not_sent": 0,
    }
    assert len(db.scalars(select(OutreachAttempt)).all()) == 1
    event = db.scalars(select(AuditEvent).where(AuditEvent.action_type == DAILY_CALLS)).one()
    assert event.change_description == (
        "campaigns=1, callbacks=0, queued=1, processed=1, reminders_sent=0, reminders_not_sent=0"
    )


def test_daily_job_respects_the_calling_rules_on_a_second_run(
    db: Session, running: dict[str, object]
) -> None:
    run_daily_calls(db, weekday_morning())
    db.commit()
    # Retry spacing (24 hours by default) stops the same patient being called again today.
    assert run_daily_calls(db, weekday_morning() + timedelta(minutes=10))["queued"] == 0


def test_daily_job_with_nothing_running_does_nothing(db: Session) -> None:
    assert run_daily_calls(db) == {
        "campaigns": 0,
        "callbacks": 0,
        "queued": 0,
        "processed": 0,
        "reminders_sent": 0,
        "reminders_not_sent": 0,
    }


def test_nightly_job_runs_the_closure_and_logs_it(db: Session) -> None:
    result = run_nightly_job(db)
    db.commit()
    assert result == {
        "follow_ups_created": 0,
        "members_closed": 0,
        "retries_exhausted": 0,
        "campaigns_completed": 0,
    }
    assert last_run_at(db, NIGHTLY_CLOSURE).date() == datetime.now().astimezone().date()


def test_nightly_job_completes_running_campaigns_whose_end_date_has_passed(
    db: Session, running: dict[str, object]
) -> None:
    """Point 14: the status follows the dates. Running until the end date; Completed the night
    after, on its own and in the audit log. A draft is left as it is."""
    from app.outreach.campaigns import create_campaign
    from app.outreach.enums import CampaignStatus
    from app.outreach.models import Campaign

    campaign = db.get(Campaign, running["campaign_id"])
    draft = create_campaign(
        db, campaign.created_by, "Old draft", date(2020, 1, 1), date(2020, 1, 31), ["Eye"]
    )
    campaign.end_date = date(2026, 3, 31)
    db.commit()

    # On its last day it keeps running.
    on_last_day = run_nightly_job(db, datetime(2026, 3, 31, 2, 0).astimezone())
    assert on_last_day["campaigns_completed"] == 0
    assert campaign.status is CampaignStatus.RUNNING

    # The night after, it is completed; the draft stays a draft.
    after = run_nightly_job(db, datetime(2026, 4, 1, 2, 0).astimezone())
    db.commit()
    assert after["campaigns_completed"] == 1
    assert campaign.status is CampaignStatus.COMPLETED
    assert draft.status is CampaignStatus.DRAFT
    event = db.scalars(
        select(AuditEvent).where(
            AuditEvent.action_type == "campaign.complete",
            AuditEvent.resource_id == campaign.campaign_id,
        )
    ).one()
    assert event.change_description == "End date 2026-03-31 passed"
    assert event.actor_user_id is None  # done by the system, not a person


def test_last_run_is_empty_before_the_first_run(db: Session) -> None:
    assert last_run_at(db, DAILY_CALLS) is None


def test_sample_worklist_adds_open_callbacks_and_follow_ups_once(
    db: Session, running: dict[str, object]
) -> None:
    from app.conversation.demo_seed import add_sample_worklist
    from app.outreach.models import WorklistItem

    first = add_sample_worklist(db)
    db.commit()
    assert first == {"callbacks": 1, "follow_ups": 1}  # one patient in the running campaign
    assert add_sample_worklist(db) == {"callbacks": 0, "follow_ups": 0}
    types = sorted(item.item_type.value for item in db.scalars(select(WorklistItem)))
    assert types == ["callback", "follow_up"]


def test_a_job_is_due_once_a_day_from_its_time() -> None:
    nine = time(9, 0)
    today = date(2026, 11, 12)
    morning = datetime.combine(today, time(8, 59))
    later = datetime.combine(today, time(9, 0))
    assert not is_due(morning, nine, None)
    assert is_due(later, nine, None)
    assert is_due(later, nine, later - timedelta(days=1))
    assert not is_due(later, nine, later)  # already ran today


def test_a_calling_run_listed_three_times_runs_once_per_time() -> None:
    runs = parse_run_times("17:00, 09:00,13:00,09:00")
    assert runs == [time(9, 0), time(13, 0), time(17, 0)]
    today = date(2026, 11, 12)
    ran_at_nine = datetime.combine(today, time(9, 5))
    one_pm = datetime.combine(today, time(13, 0))
    assert is_due(one_pm, time(13, 0), ran_at_nine)  # the morning run does not cover 13:00
    assert not is_due(one_pm, time(9, 0), ran_at_nine)
    assert not is_due(one_pm, time(17, 0), ran_at_nine)  # not yet


def test_a_late_start_runs_the_calls_once_not_once_per_missed_time() -> None:
    today = date(2026, 11, 12)
    evening = datetime.combine(today, time(18, 0))
    assert is_due(evening, time(9, 0), None)
    # That run is logged at 18:00, which covers 13:00 and 17:00 as well.
    assert not is_due(evening, time(13, 0), evening)
    assert not is_due(evening, time(17, 0), evening)


def test_the_scheduler_has_one_calling_run_per_configured_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import jobs
    from app.core.config import Settings

    settings = Settings(_env_file=None, daily_calls_at="09:00,13:00,17:00")
    monkeypatch.setattr(jobs, "get_settings", lambda: settings)
    calling = [job.run_at for job in scheduled_jobs() if job.action_type == DAILY_CALLS]
    assert calling == [time(9, 0), time(13, 0), time(17, 0)]
