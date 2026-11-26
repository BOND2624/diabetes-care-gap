"""The shared log_audit helper: the only code that writes to audit_events."""

from sqlalchemy.orm import Session

from app.access.models import AuditEvent
from app.core.database import stamp


def log_audit(
    db: Session,
    actor_id: str | None,
    action_type: str,
    resource_type: str,
    resource_id: str,
    description: str = "",
) -> None:
    event = AuditEvent(
        actor_user_id=actor_id,
        action_type=action_type,
        resource_type=resource_type,
        resource_id=resource_id,
        change_description=description,
    )
    stamp(event, actor_id)
    db.add(event)
