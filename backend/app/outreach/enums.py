"""Single source of truth for status values. See docs/02-business-requirements.md §5."""

from enum import StrEnum


class OutcomeStatus(StrEnum):
    COMPLETED = "completed"
    APPOINTMENT_SCHEDULED = "appointment_scheduled"
    CALLBACK_REQUESTED = "callback_requested"
    REFUSED = "refused"
    UNREACHABLE = "unreachable"
    VERIFICATION_FAILED = "verification_failed"
    ESCALATED = "escalated"


class AppRole(StrEnum):
    ADMIN = "admin"
    STAFF_COORDINATOR = "staff_coordinator"
    CAMPAIGN_COORDINATOR = "campaign_coordinator"
    STAFF = "staff"  # view only, except resolving the worklist items assigned to them


class ContactPreference(StrEnum):
    VOICE = "voice"
    SMS = "sms"
    MAIL = "mail"


class CareGapStatus(StrEnum):
    OPEN = "open"
    APPOINTMENT_PENDING = "appointment_pending"
    CLOSED = "closed"


class CampaignStatus(StrEnum):
    DRAFT = "draft"
    SUBMITTED = "submitted"
    APPROVED = "approved"
    RUNNING = "running"
    COMPLETED = "completed"


class CampaignMode(StrEnum):
    NORMAL = "normal"  # calls as usual: the calling job, or a person in Chat / Browser call
    AUTOMATED = "automated"  # the agent talks to a simulated patient at each planned time


class EligibilityStatus(StrEnum):
    ELIGIBLE = "eligible"
    EXCLUDED = "excluded"


class WorkflowStatus(StrEnum):
    OPEN = "open"
    PAUSED = "paused"
    CLOSED = "closed"


class CallResult(StrEnum):
    NO_ANSWER = "no_answer"
    BUSY = "busy"
    CONNECTED = "connected"
    FAILED = "failed"
    WRONG_NUMBER = "wrong_number"


class SafetyFlag(StrEnum):
    NONE = "none"
    CLINICAL = "clinical"
    EMERGENCY = "emergency"
    MEDICATION_REQUEST = "medication_request"


class OutcomeCategory(StrEnum):
    CARE_GAP = "care_gap"
    BARRIER = "barrier"
    OUTCOME = "outcome"
    ESCALATION = "escalation"


class WorklistItemType(StrEnum):
    CALLBACK = "callback"
    ESCALATION = "escalation"
    FOLLOW_UP = "follow_up"


class WorklistStatus(StrEnum):
    """Unassigned -> Assigned -> In progress -> Resolved (migration 0021).

    Every item not resolved is still waiting for a person, whatever its other status."""

    UNASSIGNED = "unassigned"  # no active person in the role its concern needs: Admin alert
    ASSIGNED = "assigned"  # given to a person (by the rule or by a coordinator)
    IN_PROGRESS = "in_progress"  # the person it is assigned to has started on it
    RESOLVED = "resolved"
    # Older values, no longer set: OPEN (before 0021) and CLAIMED (before 0016). Kept so the
    # column's allowed values never refuse an old row.
    OPEN = "open"
    CLAIMED = "claimed"


class VisitMode(StrEnum):
    IN_PERSON = "in_person"
    TELEHEALTH = "telehealth"


class AppointmentStatus(StrEnum):
    PENDING = "pending"
    BOOKED = "booked"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    NO_SHOW = "no_show"


class SlotStatus(StrEnum):
    AVAILABLE = "available"
    RESERVED = "reserved"
    BOOKED = "booked"
