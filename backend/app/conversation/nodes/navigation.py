"""Slot offer, read-back and booking. 'Booked' is said only after a confirmation id.

A call reads out a few slots. A live chat instead shows the next two dates that have free
slots (with how many each has), then that day's times, then asks to confirm; only an explicit
yes books, and the booking checks the slot again (it may have just been taken).
"""

from app.conversation.adapters.contracts import Choice, SchedulerUnavailable, SlotTaken
from app.conversation.adapters.database_scheduler import clock_time, day_words
from app.conversation.nodes.picking import pick_day, pick_time
from app.conversation.state import CallState, CallStep, RecordedOutcome
from app.conversation.tools import CallTools
from app.outreach.enums import OutcomeStatus
from app.voice_agent.domain import availability_words

DATES_OFFERED = 2
CONFIRM = Choice("Confirm Booking", "Yes, confirm the booking", "confirm")
CHOOSE_AGAIN = Choice("Choose Another Slot", "Choose another slot", "confirm")


def _system_failure(state: CallState, tools: CallTools) -> str:
    state.outcomes.append(RecordedOutcome("ESCALATE_SYSTEM_FAILURE"))
    state.end_call(OutcomeStatus.ESCALATED, "SYSTEM_FAILURE", "Team member to call back")
    return tools.say(state, "system_issue")


def _no_capacity(state: CallState, tools: CallTools) -> str:
    state.outcomes.append(RecordedOutcome("ESCALATE_SCHEDULER"))
    state.end_call(
        OutcomeStatus.CALLBACK_REQUESTED, "NO_CAPACITY_CALLBACK", "Scheduler to call back"
    )
    return tools.say(state, "no_capacity")


def offer_slots(state: CallState, tools: CallTools) -> str:
    if state.pick_date_first:
        return offer_dates(state, tools)
    try:
        state.offered_slots = tools.scheduler.list_slots(state.patient.care_gap_code)
    except SchedulerUnavailable:
        return _system_failure(state, tools)

    if not state.offered_slots:
        return _no_capacity(state, tools)

    state.step = CallStep.SLOT_SELECTION
    return tools.say(
        state, "offer_slots", slots=spoken_choices([s.spoken_text for s in state.offered_slots])
    )


# ------------------------------------------------------------------ chat: date, time, confirm
def _slot_count(count: int) -> str:
    return f"{count} {'slot' if count == 1 else 'slots'}"


def _dates_text(state: CallState) -> str:
    """'Tuesday 24 November (plenty of times) or Wednesday 25 November (a few times)': how full each
    day is in words; the exact counts are on the buttons."""
    days = [
        f"{offer.day:%A} {day_words(offer.day)} ({availability_words(len(offer.slots))})"
        for offer in state.offered_dates
    ]
    return " or ".join(days) if len(days) <= 2 else ", ".join(days[:-1]) + f" or {days[-1]}"


def _date_choices(state: CallState) -> list[Choice]:
    return [
        Choice(f"{offer.day.day} {offer.day:%b}: {_slot_count(len(offer.slots))}",
               day_words(offer.day), "date")
        for offer in state.offered_dates
    ]


def _times_text(state: CallState) -> str:
    return ", ".join(clock_time(slot.starts_at) for slot in state.offered_slots if slot.starts_at)


def _time_choices(state: CallState) -> list[Choice]:
    return [
        Choice(clock_time(slot.starts_at), clock_time(slot.starts_at), "time")
        for slot in state.offered_slots
        if slot.starts_at
    ]


def offer_dates(state: CallState, tools: CallTools) -> str:
    """The next two dates with free slots for this visit, and how many each has."""
    try:
        state.offered_dates = tools.scheduler.next_dates(
            state.patient.care_gap_code, DATES_OFFERED
        )
    except SchedulerUnavailable:
        return _system_failure(state, tools)
    if not state.offered_dates:
        return _no_capacity(state, tools)
    state.selected_slot = None
    state.step = CallStep.DATE_SELECTION
    state.choices = _date_choices(state)
    return tools.say(state, "offer_dates", dates=_dates_text(state))


def handle_date_selection(state: CallState, utterance: str, tools: CallTools) -> str:
    intent = tools.intent(utterance)
    if intent == "later":
        from app.conversation.nodes.callbacks import offer_call_dates

        return offer_call_dates(state, utterance, tools)
    index = pick_day(utterance, [offer.day for offer in state.offered_dates])
    if index is None:
        if intent == "no":
            state.end_call(OutcomeStatus.REFUSED, "DECLINED", "Suppress outreach for 90 days")
            return tools.say(state, "refusal_ok")
        state.choices = _date_choices(state)
        return tools.say(state, "date_retry", dates=_dates_text(state))
    chosen = state.offered_dates[index]
    state.chosen_day = chosen.day
    state.offered_slots = list(chosen.slots)
    state.step = CallStep.TIME_SELECTION
    state.choices = _time_choices(state)
    return tools.say(state, "offer_times", day=day_words(chosen.day), times=_times_text(state))


def _wants_other_day(utterance: str) -> bool:
    lowered = utterance.lower()
    return any(
        phrase in lowered
        for phrase in ("another day", "other day", "different day", "another date", "other date",
                       "different date", "choose another", "something else", "go back")
    )


def handle_time_selection(state: CallState, utterance: str, tools: CallTools) -> str:
    if _wants_other_day(utterance):
        return offer_dates(state, tools)
    index = pick_time(utterance, [slot.starts_at for slot in state.offered_slots if slot.starts_at])
    day = day_words(state.chosen_day) if state.chosen_day else ""
    if index is None:
        state.choices = _time_choices(state)
        return tools.say(state, "time_retry", day=day, times=_times_text(state))
    state.selected_slot = state.offered_slots[index]
    state.step = CallStep.READ_BACK
    state.choices = [CONFIRM, CHOOSE_AGAIN]
    starts = state.selected_slot.starts_at
    picked = f"{day} at {clock_time(starts)}" if starts else state.selected_slot.spoken_text
    return tools.say(state, "confirm_slot", slot=picked)


PLACE = ", at "


def spoken_choices(texts: list[str]) -> str:
    """The options as a person would list them. When every time is at the same place, the place
    is said once at the end instead of after every time:
    'Friday at 2 in the afternoon, or Monday at 9 in the morning, both at Northside Primary Care'
    """
    places = {text.rpartition(PLACE)[2] for text in texts if PLACE in text}
    if len(texts) < 2 or len(places) != 1 or not all(PLACE in text for text in texts):
        return "; or ".join(texts)
    times = [text.rpartition(PLACE)[0] for text in texts]
    listed = f"{', '.join(times[:-1])}, or {times[-1]}"
    return f"{listed}, {'both' if len(times) == 2 else 'all'} at {places.pop()}"


def handle_slot_selection(state: CallState, utterance: str, tools: CallTools) -> str:
    if tools.intent(utterance) == "no":
        state.end_call(OutcomeStatus.REFUSED, "DECLINED", "Suppress outreach for 90 days")
        return tools.say(state, "refusal_ok")

    selection = tools.model.extract(utterance, "selection")["selection"]
    if not selection or int(selection) >= len(state.offered_slots):
        return tools.say(state, "offer_retry")
    state.selected_slot = state.offered_slots[int(selection)]
    state.step = CallStep.READ_BACK
    return tools.say(state, "read_back", slot=state.selected_slot.spoken_text)


def handle_read_back(state: CallState, utterance: str, tools: CallTools) -> str:
    slot = state.selected_slot
    if slot is None or tools.intent(utterance) != "yes":
        return offer_slots(state, tools)  # commit only after an explicit yes

    try:
        confirmation_id = tools.scheduler.book(slot.slot_id, state.patient.patient_token)
    except SlotTaken:
        return f"{tools.say(state, 'slot_taken')} {offer_slots(state, tools)}"
    except SchedulerUnavailable:
        return _system_failure(state, tools)

    state.outcome_status = OutcomeStatus.APPOINTMENT_SCHEDULED
    state.next_action = "Send reminders"
    state.step = CallStep.ENDED
    return tools.say(state, "booked", slot=slot.spoken_text, confirmation_id=confirmation_id)
