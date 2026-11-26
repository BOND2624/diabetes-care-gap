"""The Scheduler contract over our own appointment_slots table, for simulated booking."""

from datetime import date, datetime, time

from sqlalchemy.orm import Session

from app.conversation.adapters.contracts import (
    DateOffer,
    SchedulerUnavailable,
    SlotOffer,
    SlotTaken,
)
from app.core.errors import ApiError
from app.outreach import appointments
from app.outreach.appointments import BookingRequest
from app.outreach.enums import SlotStatus, VisitMode
from app.voice_agent.domain import spoken_moment

MAX_SLOTS_OFFERED = 3


def clock_time(moment: datetime) -> str:
    """'2:00 PM', '10:30 AM': a time as the chat shows it on a button."""
    hour = moment.hour % 12 or 12
    return f"{hour}:{moment.minute:02d} {'AM' if moment.hour < 12 else 'PM'}"


def day_words(day: date) -> str:
    """'21 November' (no leading zero, on every platform)."""
    return f"{day.day} {day:%B}"


def written_moment(moment: datetime) -> str:
    """'Friday, 21 November at 2:00 PM': a booked time, read back in the chat."""
    return f"{moment:%A}, {day_words(moment.date())} at {clock_time(moment)}"


def spoken_slot(day: date, start: time, location: str) -> str:
    """Day, date, time and location, the way a person says them (the booking read-back):
    'Thursday, November 12th at 10:30 in the morning, at Northside Primary Care'."""
    return f"{spoken_moment(datetime.combine(day, start))}, at {location}"


class DatabaseScheduler:
    def __init__(
        self,
        db: Session,
        campaign_member_id: str,
        care_gap_id: str,
        conversation_id: str,
        campaign_dates: tuple[date, date],
    ) -> None:
        self._db = db
        self._campaign_member_id = campaign_member_id
        self._care_gap_id = care_gap_id
        self._conversation_id = conversation_id
        self._campaign_dates = campaign_dates

    def list_slots(self, care_gap_code: str) -> list[SlotOffer]:
        """Free slots at a clinic that offers this visit, inside the campaign's dates.

        From tomorrow on: never a time that has passed or is too soon. The same rules the
        campaign's schedule-availability panel counts with, so the panel and the calls agree.
        """
        service = appointments.service_for_gap_code(self._db, care_gap_code)
        if service is None:
            return []
        start, end = self._campaign_dates
        slots = appointments.list_slots(
            self._db,
            None,
            SlotStatus.AVAILABLE,
            from_date=max(start, appointments.first_bookable_day()),
            to_date=end,
            service=service,
        )
        return [
            SlotOffer(
                slot.slot_id,
                spoken_slot(slot.appointment_date, slot.start_time, slot.location),
                datetime.combine(slot.appointment_date, slot.start_time),
            )
            for slot in slots[:MAX_SLOTS_OFFERED]
        ]

    def next_dates(self, care_gap_code: str, limit: int = 2) -> list[DateOffer]:
        """The next `limit` days with a free slot for this visit inside the campaign's dates,
        each with every free time that day (what the chat offers: days first, then times).
        One hospital, so the read-back names the day and time only."""
        service = appointments.service_for_gap_code(self._db, care_gap_code)
        if service is None:
            return []
        start, end = self._campaign_dates
        days = appointments.available_dates(self._db, service, start, end, limit)
        return [
            DateOffer(
                found.day,
                [
                    SlotOffer(
                        slot.slot_id,
                        written_moment(datetime.combine(slot.appointment_date, slot.start_time)),
                        datetime.combine(slot.appointment_date, slot.start_time),
                    )
                    for slot in found.slots
                ],
            )
            for found in days
        ]

    def book(self, slot_id: str, patient_token: str) -> str:
        request = BookingRequest(
            campaign_member_id=self._campaign_member_id,
            care_gap_id=self._care_gap_id,
            slot_id=slot_id,
            visit_mode=VisitMode.IN_PERSON,
            conversation_id=self._conversation_id,
        )
        try:
            return appointments.book(self._db, None, request).confirmation_id
        except ApiError as error:
            if error.code in ("slot_unavailable", "slot_in_past"):
                raise SlotTaken from error
            raise SchedulerUnavailable from error
