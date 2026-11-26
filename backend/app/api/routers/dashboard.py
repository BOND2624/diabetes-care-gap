from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response

from app.access.audit import log_audit
from app.api.dependencies import CanViewDashboard, DbSession
from app.api.schemas.dashboard import (
    AiPerformance,
    DashboardSummary,
    DayCount,
    OutcomeCount,
    SlotCapacity,
)
from app.core.errors import ApiError
from app.outreach.enums import OutcomeCategory
from app.reporting import dashboard, exports
from app.reporting.dashboard import MAX_TREND_DAYS, DashboardScope

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


def dashboard_scope(
    campaign_id: str | None = None,
    language: Annotated[str | None, Query(max_length=10)] = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> DashboardScope:
    """The filters every dashboard view and export share. Dates are inclusive, in UTC."""
    if date_from and date_to and date_from > date_to:
        raise ApiError(422, "invalid_date_range", "The start date must be on or before the end")
    return DashboardScope(campaign_id, language or None, date_from, date_to)


Scope = Annotated[DashboardScope, Depends(dashboard_scope)]


@router.get("/summary")
def summary(db: DbSession, _: CanViewDashboard, scope: Scope) -> DashboardSummary:
    return DashboardSummary(**dashboard.summary(db, scope))


@router.get("/outcomes")
def outcomes(
    db: DbSession,
    _: CanViewDashboard,
    scope: Scope,
    category: OutcomeCategory | None = None,
    primary_only: bool = False,
) -> list[OutcomeCount]:
    rows = dashboard.outcome_counts(db, scope, category, primary_only)
    return [OutcomeCount(**row) for row in rows]


@router.get("/ai-performance")
def ai_performance(db: DbSession, _: CanViewDashboard, scope: Scope) -> AiPerformance:
    return AiPerformance(**dashboard.ai_performance(db, scope))


@router.get("/calls-per-day")
def calls_per_day(
    db: DbSession,
    _: CanViewDashboard,
    scope: Scope,
    days: Annotated[int, Query(ge=1, le=MAX_TREND_DAYS)] = 14,
) -> list[DayCount]:
    """The chosen date range, or the last `days` days when no range is given."""
    _, count = dashboard.trend_days(scope, days)
    if count > MAX_TREND_DAYS:
        raise ApiError(
            422, "date_range_too_long", f"Choose {MAX_TREND_DAYS} days or fewer for the trend"
        )
    return [DayCount(**row) for row in dashboard.calls_per_day(db, scope, days)]


@router.get("/capacity")
def capacity(db: DbSession, _: CanViewDashboard) -> SlotCapacity:
    return SlotCapacity(**dashboard.slot_capacity(db))


@router.get(
    "/export/calls.csv",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}, "description": "One row per call"}},
)
def export_calls(db: DbSession, principal: CanViewDashboard, scope: Scope) -> Response:
    """Every call matching the dashboard filters, as CSV. Patients appear by id only."""
    text, count = exports.calls_csv(db, scope)
    filters = ", ".join(
        f"{name}={value}"
        for name, value in (
            ("campaign", scope.campaign_id),
            ("language", scope.language),
            ("from", scope.date_from),
            ("to", scope.date_to),
        )
        if value
    )
    log_audit(
        db,
        principal.user_id,
        "report.export",
        "report",
        "calls.csv",
        f"{count} calls" + (f" ({filters})" if filters else ""),
    )
    return Response(
        content=text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="calls.csv"'},
    )
