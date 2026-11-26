"""Callbacks, escalations and follow-ups waiting for a person."""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import AuditColumns, Base, enum_column, new_id
from app.outreach.enums import WorklistItemType, WorklistStatus


class WorklistItem(AuditColumns, Base):
    __tablename__ = "worklist_items"

    worklist_item_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    campaign_member_id: Mapped[str] = mapped_column(
        ForeignKey("campaign_members.campaign_member_id"), index=True
    )
    item_type: Mapped[WorklistItemType] = mapped_column(enum_column(WorklistItemType))
    status: Mapped[WorklistStatus] = mapped_column(
        enum_column(WorklistStatus), default=WorklistStatus.UNASSIGNED, index=True
    )
    reason: Mapped[str] = mapped_column(String(200))
    callback_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Who the item is assigned to (the column kept its old name; see migration 0016).
    claimed_by: Mapped[str | None] = mapped_column(ForeignKey("app_users.user_id"))
    # How it was assigned (migration 0021): the role the rule chose for its concern, whether
    # the rule ("automatic") or a coordinator ("manual") assigned it, and when.
    assigned_role: Mapped[str | None] = mapped_column(String(40))
    assignment_source: Mapped[str | None] = mapped_column(String(20))
    assigned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_by: Mapped[str | None] = mapped_column(ForeignKey("app_users.user_id"))
    resolution_notes: Mapped[str | None] = mapped_column(Text)
    source_conversation_id: Mapped[str | None] = mapped_column(
        ForeignKey("conversations.conversation_id")
    )
