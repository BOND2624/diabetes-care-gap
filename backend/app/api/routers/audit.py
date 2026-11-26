from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import func, select

from app.access.models import AppUser, AuditEvent
from app.api.dependencies import AdminOnly, DbSession, Paging
from app.api.schemas.access import AuditEventOut
from app.api.schemas.common import Page

router = APIRouter(prefix="/audit-events", tags=["audit"])


# Read-only on purpose: rows are written only by log_audit and never changed.
@router.get("")
def list_audit_events(
    db: DbSession,
    _: AdminOnly,
    paging: Paging,
    actor: str | None = None,
    action: str | None = None,
    from_: Annotated[datetime | None, Query(alias="from")] = None,
    to: datetime | None = None,
    actor_email: str | None = None,
    action_contains: str | None = None,
) -> Page[AuditEventOut]:
    query = select(AuditEvent, AppUser.email).outerjoin(
        AppUser, AppUser.user_id == AuditEvent.actor_user_id
    )
    if actor_email:
        query = query.where(AppUser.email.icontains(actor_email.strip(), autoescape=True))
    if action_contains:
        query = query.where(
            AuditEvent.action_type.icontains(action_contains.strip(), autoescape=True)
        )
    if actor is not None:
        query = query.where(AuditEvent.actor_user_id == actor)
    if action is not None:
        query = query.where(AuditEvent.action_type == action)
    if from_ is not None:
        query = query.where(AuditEvent.occurred_at >= from_)
    if to is not None:
        query = query.where(AuditEvent.occurred_at <= to)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.execute(
        query.order_by(AuditEvent.occurred_at.desc())
        .offset((paging.page - 1) * paging.page_size)
        .limit(paging.page_size)
    )
    items = [
        AuditEventOut.model_validate(event).model_copy(update={"actor_email": email})
        for event, email in rows
    ]
    return Page(items=items, total=total, page=paging.page, page_size=paging.page_size)
