"""Read-only dashboard queries. This module never writes.

Every query takes a DashboardScope:
- campaign and language narrow everything about patients (members, calls, outcomes, worklist);
- the date range narrows events that happen on a day: calls (by dial time) and appointments
  (by visit time). Eligibility counts, open worklist and care gaps describe the current state,
  so dates do not apply to them. Days are UTC, the way timestamps are stored.
"""

from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import ColumnElement, Select, case, func, select
from sqlalchemy.orm import Session

from app.core.database import as_utc
from app.outreach.enums import (
    AppointmentStatus,
    CallResult,
    EligibilityStatus,
    OutcomeCategory,
    SlotStatus,
    WorklistStatus,
)
from app.outreach.models import (
    Appointment,
    AppointmentSlot,
    CallOutcome,
    CallOutcomeCode,
    CampaignCareGap,
    CampaignMember,
    Conversation,
    OutreachAttempt,
    Patient,
    PatientCareGap,
    WorklistItem,
)

MAX_TREND_DAYS = 90


@dataclass(frozen=True)
class DashboardScope:
    campaign_id: str | None = None
    language: str | None = None
    date_from: date | None = None
    date_to: date | None = None  # inclusive

    def window(self) -> tuple[datetime | None, datetime | None]:
        """[start, end) in UTC for the chosen days."""
        start = datetime.combine(self.date_from, time.min, UTC) if self.date_from else None
        end = (
            datetime.combine(self.date_to + timedelta(days=1), time.min, UTC)
            if self.date_to
            else None
        )
        return start, end


def _for_campaign(query: Select, scope: DashboardScope) -> Select:
    """Campaign and language: who the numbers are about. Needs CampaignMember in the query."""
    if scope.campaign_id is not None:
        query = query.where(CampaignMember.campaign_id == scope.campaign_id)
    if scope.language is not None:
        speakers = select(Patient.patient_id).where(Patient.preferred_language == scope.language)
        query = query.where(CampaignMember.patient_id.in_(speakers))
    return query


def _in_dates(query: Select, column: ColumnElement[datetime], scope: DashboardScope) -> Select:
    start, end = scope.window()
    if start is not None:
        query = query.where(column >= start)
    if end is not None:
        query = query.where(column < end)
    return query


def _calls(query: Select, scope: DashboardScope) -> Select:
    return _in_dates(_for_campaign(query, scope), OutreachAttempt.dialed_at, scope)


def _attempts_query(*columns: object) -> Select:
    return (
        select(*columns)
        .select_from(OutreachAttempt)
        .join(
            CampaignMember,
            CampaignMember.campaign_member_id == OutreachAttempt.campaign_member_id,
        )
    )


def summary(db: Session, scope: DashboardScope) -> dict[str, object]:
    member_count = func.count(CampaignMember.campaign_member_id)
    members_by_status = dict(
        db.execute(
            _for_campaign(
                select(CampaignMember.eligibility_status, member_count).group_by(
                    CampaignMember.eligibility_status
                ),
                scope,
            )
        ).all()
    )
    connected = func.sum(case((OutreachAttempt.call_result == CallResult.CONNECTED, 1), else_=0))
    calls_made, calls_connected = db.execute(
        _calls(_attempts_query(func.count(), connected), scope)
    ).one()
    verified = db.scalar(
        _calls(
            _attempts_query(func.count())
            .join(Conversation, Conversation.attempt_id == OutreachAttempt.attempt_id)
            .where(Conversation.verification_passed_at.is_not(None)),
            scope,
        )
    )
    appointments = db.scalar(
        _in_dates(
            _for_campaign(
                select(func.count())
                .select_from(Appointment)
                .join(
                    CampaignMember,
                    CampaignMember.campaign_member_id == Appointment.campaign_member_id,
                )
                .where(Appointment.status != AppointmentStatus.CANCELLED),
                scope,
            ),
            Appointment.appointment_start,
            scope,
        )
    )
    open_worklist = db.scalar(
        _for_campaign(
            select(func.count())
            .select_from(WorklistItem)
            .join(
                CampaignMember,
                CampaignMember.campaign_member_id == WorklistItem.campaign_member_id,
            )
            .where(WorklistItem.status != WorklistStatus.RESOLVED),
            scope,
        )
    )
    gaps_by_type = _for_campaign(
        select(PatientCareGap.care_gap_code, func.count())
        .join(CampaignMember, CampaignMember.patient_id == PatientCareGap.patient_id)
        .join(
            CampaignCareGap,
            (CampaignCareGap.campaign_id == CampaignMember.campaign_id)
            & (CampaignCareGap.care_gap_code == PatientCareGap.care_gap_code),
        )
        .group_by(PatientCareGap.care_gap_code),
        scope,
    )
    calls_made = calls_made or 0
    calls_connected = calls_connected or 0
    return {
        "eligible": members_by_status.get(EligibilityStatus.ELIGIBLE, 0),
        "excluded": members_by_status.get(EligibilityStatus.EXCLUDED, 0),
        "calls_made": calls_made,
        "calls_connected": calls_connected,
        "connect_rate": round(calls_connected / calls_made, 3) if calls_made else 0.0,
        "verified": verified or 0,
        "appointments_booked": appointments or 0,
        "open_worklist": open_worklist or 0,
        "gaps_by_type": dict(db.execute(gaps_by_type).all()),
    }


def outcome_counts(
    db: Session, scope: DashboardScope, category: OutcomeCategory | None, primary_only: bool
) -> list[dict[str, object]]:
    query = (
        select(
            CallOutcome.outcome_code,
            CallOutcomeCode.category,
            CallOutcomeCode.label,
            func.count().label("count"),
        )
        .join(CallOutcomeCode, CallOutcomeCode.outcome_code == CallOutcome.outcome_code)
        .join(OutreachAttempt, OutreachAttempt.attempt_id == CallOutcome.attempt_id)
        .join(
            CampaignMember,
            CampaignMember.campaign_member_id == OutreachAttempt.campaign_member_id,
        )
        .group_by(CallOutcome.outcome_code, CallOutcomeCode.category, CallOutcomeCode.label)
        .order_by(func.count().desc())
    )
    if category is not None:
        query = query.where(CallOutcomeCode.category == category)
    if primary_only:
        query = query.where(CallOutcome.is_primary)
    rows = db.execute(_calls(query, scope)).all()
    return [
        {"outcome_code": code, "category": cat.value, "label": label, "count": count}
        for code, cat, label, count in rows
    ]


def ai_performance(db: Session, scope: DashboardScope) -> dict[str, object]:
    passed = func.sum(case((Conversation.safety_check_passed.is_(True), 1), else_=0))
    estimated = func.sum(case((Conversation.tokens_estimated.is_(True), 1), else_=0))
    query = _attempts_query(
        func.count(Conversation.conversation_id),
        func.count(Conversation.safety_check_passed),
        func.avg(Conversation.ai_avg_latency_ms),
        func.sum(Conversation.prompt_tokens),
        func.sum(Conversation.completion_tokens),
        passed,
        estimated,
    ).join(Conversation, Conversation.attempt_id == OutreachAttempt.attempt_id)
    (
        total,
        safety_checked,
        latency,
        prompt_tokens,
        completion_tokens,
        safety_passed,
        estimated_count,
    ) = db.execute(_calls(query, scope)).one()
    return {
        "conversations": total,
        "avg_latency_ms": round(float(latency), 1) if latency is not None else None,
        "prompt_tokens": prompt_tokens or 0,
        "completion_tokens": completion_tokens or 0,
        "conversations_with_estimated_tokens": estimated_count or 0,
        # Only conversations a safety evaluation has actually scored count towards this rate.
        "safety_pass_rate": (
            round((safety_passed or 0) / safety_checked, 3) if safety_checked else None
        ),
    }


def trend_days(scope: DashboardScope, days: int, today: date | None = None) -> tuple[date, int]:
    """First day and number of days for the trend: the chosen range, else the last `days` days.

    An open-ended range runs from date_from to today, or covers `days` days up to date_to.
    """
    today = today or datetime.now(UTC).date()
    last = scope.date_to or today
    first = scope.date_from or last - timedelta(days=days - 1)
    return first, (last - first).days + 1


def calls_per_day(
    db: Session, scope: DashboardScope, days: int, today: date | None = None
) -> list[dict[str, object]]:
    """Calls and connected calls for each day of the trend, oldest first, zeros included.

    Days are counted in UTC, the way timestamps are stored, so every database agrees.
    """
    first, count = trend_days(scope, days, today)
    window = DashboardScope(
        scope.campaign_id, scope.language, first, first + timedelta(days=count - 1)
    )
    rows = db.execute(
        _calls(_attempts_query(OutreachAttempt.dialed_at, OutreachAttempt.call_result), window)
    ).all()
    calls: Counter[date] = Counter()
    connected: Counter[date] = Counter()
    for dialed_at, result in rows:
        day = as_utc(dialed_at).astimezone(UTC).date()
        calls[day] += 1
        if result is CallResult.CONNECTED:
            connected[day] += 1
    return [
        {"date": day, "calls": calls[day], "connected": connected[day]}
        for day in (first + timedelta(days=offset) for offset in range(count))
    ]


def slot_capacity(db: Session, today: date | None = None) -> dict[str, int]:
    """Upcoming bookable capacity: how many future slots are in each status."""
    today = today or date.today()
    counts = dict(
        db.execute(
            select(AppointmentSlot.slot_status, func.count())
            .where(AppointmentSlot.appointment_date >= today)
            .group_by(AppointmentSlot.slot_status)
        ).all()
    )
    return {status.value: counts.get(status, 0) for status in SlotStatus}
