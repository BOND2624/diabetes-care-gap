"""Scheduled jobs: the daily calling run and the nightly closed-loop check.

Run one job now (what a cron entry or an Azure Container Apps Job calls):
    python -m app.jobs daily-calls
    python -m app.jobs nightly-closure

    python -m app.jobs agent-calls

Or keep a scheduler running that starts each job at the times in .env (server local time,
HH:MM). DAILY_CALLS_AT may list several times, e.g. 09:00,13:00,17:00; NIGHTLY_CLOSURE_AT is one
time; the agent's calls run every 10 minutes of the calling window (one call per slot, as the
agent call planner shares them out between the campaigns):
    python -m app.jobs schedule

Each run is written to the audit log (job.daily_calls, job.agent_calls, job.nightly_closure).
The scheduler reads that log to know whether a run already happened at or after its time today,
so restarting it never repeats a run. Every calling rule still applies inside the job: campaign
status and dates, the campaign's and the patient's calling windows, the daily limit, attempts,
retry spacing and consent. Retry spacing stops a patient being called twice in one day.
"""

import logging
import sys
import time as clock
from argparse import ArgumentParser
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, time

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

import app.outreach.models  # noqa: F401  (registers the tables)
from app.access.audit import log_audit
from app.access.models import AuditEvent
from app.ai.providers import get_reminder_sender
from app.conversation.reminders import send_due_reminders
from app.conversation.worker import drain_queue
from app.core.config import get_settings
from app.core.database import as_utc, get_engine, utc_now
from app.core.logging import configure_logging
from app.outreach.agent_calendar import CALL_SLOT_MINUTES, calling_hours, room_this_hour
from app.outreach.batches import queue_due_callbacks, queue_planned_calls
from app.outreach.campaigns import complete_ended_campaigns
from app.outreach.closure import run_nightly_closure
from app.outreach.enums import CampaignStatus
from app.outreach.job_queue import get_job_queue
from app.outreach.models import Campaign
from app.outreach.pack import load_pack

logger = logging.getLogger("app.jobs")

DAILY_CALLS = "job.daily_calls"
CALLBACKS = "job.callbacks"
AGENT_CALLS = "job.agent_calls"
NIGHTLY_CLOSURE = "job.nightly_closure"
CHECK_EVERY_SECONDS = 30


def _make_due_calls(db: Session, moment: datetime) -> tuple[int, int, int]:
    """Callbacks booked for now go first (they were promised), then the call the agent call
    planner has for the slot under way. The callbacks are made before the plan is read, so the
    plan sees their calls and never puts a second call in the same slot."""
    queue = get_job_queue()
    pack = load_pack()
    callbacks = queue_due_callbacks(db, queue, moment, room_this_hour(db, moment))
    processed = drain_queue(db, queue, pack, moment=moment)
    queued = queue_planned_calls(db, queue, moment)
    processed += drain_queue(db, queue, pack, moment=moment)
    return callbacks, queued, processed


def run_daily_calls(db: Session, moment: datetime | None = None) -> dict[str, int]:
    """The calls due now (callbacks, then the planned call for this slot) and the day-before
    reminders for tomorrow's visits."""
    moment = moment or utc_now()
    running = db.scalar(
        select(func.count()).select_from(Campaign).where(Campaign.status == CampaignStatus.RUNNING)
    )
    callbacks, queued, processed = _make_due_calls(db, moment)
    reminders = send_due_reminders(db, get_reminder_sender(), load_pack(), moment)
    result = {
        "campaigns": running or 0,
        "callbacks": callbacks,
        "queued": queued,
        "processed": processed,
        **reminders,
    }
    log_audit(db, None, DAILY_CALLS, "job", "daily_calls", _describe(result))
    return result


def run_agent_calls(db: Session, moment: datetime | None = None) -> dict[str, int]:
    """Every 10-minute slot of the calling window: the agent makes the call due in it."""
    callbacks, queued, processed = _make_due_calls(db, moment or utc_now())
    result = {"callbacks": callbacks, "queued": queued, "processed": processed}
    log_audit(db, None, AGENT_CALLS, "job", "agent_calls", _describe(result))
    return result


def run_callbacks(db: Session, moment: datetime | None = None) -> dict[str, int]:
    """Every calling hour: the agent makes the callbacks booked in its calendar for that hour."""
    queue = get_job_queue()
    moment = moment or utc_now()
    callbacks = queue_due_callbacks(db, queue, moment)
    processed = drain_queue(db, queue, load_pack(), moment=moment)
    result = {"callbacks": callbacks, "processed": processed}
    log_audit(db, None, CALLBACKS, "job", "callbacks", _describe(result))
    return result


def run_nightly_job(db: Session, moment: datetime | None = None) -> dict[str, int]:
    """Follow-ups for unconfirmed visits; close members whose gaps are all closed; and mark
    running campaigns whose end date has passed as Completed (the status follows the dates)."""
    result = run_nightly_closure(db, moment)
    today = (moment or datetime.now()).astimezone().date()
    result["campaigns_completed"] = complete_ended_campaigns(db, today)
    log_audit(db, None, NIGHTLY_CLOSURE, "job", "nightly_closure", _describe(result))
    return result


def _describe(result: dict[str, int]) -> str:
    return ", ".join(f"{key}={value}" for key, value in result.items())


def run_job(job: Callable[[Session], dict[str, int]]) -> dict[str, int]:
    """One job in one transaction: everything is saved, or nothing is."""
    with sessionmaker(bind=get_engine(), expire_on_commit=False)() as db:
        try:
            result = job(db)
            db.commit()
        except Exception:
            db.rollback()
            raise
    return result


def last_run_at(db: Session, action_type: str) -> datetime | None:
    """When a job last ran (local time), from the audit log."""
    latest = db.scalar(
        select(func.max(AuditEvent.occurred_at)).where(AuditEvent.action_type == action_type)
    )
    return as_utc(latest).astimezone() if latest is not None else None


def is_due(now: datetime, run_at: time, last_run: datetime | None) -> bool:
    """Due from `run_at` (local time) until it has run at or after that time today.

    A job listed at several times runs once per time. If the scheduler starts late, one run
    covers every time already passed, so a restart never runs a job twice in a row.
    """
    now = _local_naive(now)
    if now.time() < run_at:
        return False
    return last_run is None or _local_naive(last_run) < datetime.combine(now.date(), run_at)


def _local_naive(moment: datetime) -> datetime:
    """Server local wall-clock time, so aware and naive values compare."""
    return moment.astimezone().replace(tzinfo=None) if moment.tzinfo else moment


def parse_run_times(value: str) -> list[time]:
    """'09:00,13:00,17:00' -> the times, sorted, each once."""
    return sorted({time.fromisoformat(part.strip()) for part in value.split(",") if part.strip()})


@dataclass(frozen=True)
class ScheduledJob:
    action_type: str
    run_at: time
    job: Callable[[Session], dict[str, int]]


def settings_calling_hours() -> list[int] | None:
    """The calling hours from Settings, or None when the database cannot be read."""
    try:
        with sessionmaker(bind=get_engine())() as db:
            return calling_hours(db)
    except SQLAlchemyError:
        return None


def scheduled_jobs(callback_hours: list[int] | None = None) -> list[ScheduledJob]:
    settings = get_settings()
    calling_runs = [
        ScheduledJob(DAILY_CALLS, run_at, run_daily_calls)
        for run_at in parse_run_times(settings.daily_calls_at)
    ]
    # The agent's calls: one run per 10-minute slot of every calling hour (the Settings window,
    # read when the scheduler starts; the default 08:00-21:00 window otherwise). Each run makes
    # the callbacks due and the call the planner has for that slot.
    hours = callback_hours if callback_hours is not None else list(range(8, 21))
    agent_runs = [
        ScheduledJob(AGENT_CALLS, time(hour, minute), run_agent_calls)
        for hour in hours
        for minute in range(0, 60, CALL_SLOT_MINUTES)
    ]
    return [
        *calling_runs,
        *agent_runs,
        ScheduledJob(
            NIGHTLY_CLOSURE, time.fromisoformat(settings.nightly_closure_at), run_nightly_job
        ),
    ]


def run_due_jobs(now: datetime, jobs: list[ScheduledJob]) -> list[str]:
    """Runs each job that is due now. A failing job is logged and retried on the next check."""
    ran = []
    for scheduled in jobs:
        with sessionmaker(bind=get_engine())() as db:
            last_run = last_run_at(db, scheduled.action_type)
        if not is_due(now, scheduled.run_at, last_run):
            continue
        try:
            result = run_job(scheduled.job)
        except Exception:
            logger.exception("%s failed; it will be tried again", scheduled.action_type)
            continue
        logger.info("%s done: %s", scheduled.action_type, _describe(result))
        ran.append(scheduled.action_type)
    return ran


def schedule_forever() -> None:
    jobs = scheduled_jobs(settings_calling_hours())
    for scheduled in jobs:
        logger.info("%s runs daily at %s", scheduled.action_type, scheduled.run_at)
    while True:
        run_due_jobs(datetime.now().astimezone(), jobs)
        clock.sleep(CHECK_EVERY_SECONDS)


def main(argv: list[str] | None = None) -> None:
    configure_logging()
    parser = ArgumentParser(prog="python -m app.jobs", description=__doc__.splitlines()[0])
    parser.add_argument(
        "command", choices=("daily-calls", "agent-calls", "nightly-closure", "schedule")
    )
    args = parser.parse_args(argv)
    if args.command == "schedule":
        try:
            schedule_forever()
        except KeyboardInterrupt:
            logger.info("Scheduler stopped")
        return
    job = {
        "daily-calls": run_daily_calls,
        "agent-calls": run_agent_calls,
        "nightly-closure": run_nightly_job,
    }[args.command]
    result = run_job(job)
    print(_describe(result))


if __name__ == "__main__":
    main(sys.argv[1:])
