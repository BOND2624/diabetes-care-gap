"""A callback the patient chooses from the agent's free call times (live chat).

"Call me later" with a time ("tomorrow at 5 pm") keeps that time, as before. Without one, the
chat shows the next two days that still have free places in the agent's call calendar, then
that day's times; the chosen time is booked as the callback (and shows in the Call Schedule).
A call (no buttons) keeps the old behaviour: the first free time from the next working day.
"""

from app.conversation.adapters.contracts import Choice
from app.conversation.adapters.database_scheduler import clock_time, day_words, written_moment
from app.conversation.nodes.picking import pick_day, pick_time
from app.conversation.state import CallState, CallStep
from app.conversation.tools import CallTools
from app.outreach.enums import OutcomeStatus

CHOSEN_CALLBACK = "Call back at the time the patient chose"
# The call ran out of time: a PERSON calls back (the agent does not make this callback itself;
# app.outreach.batches leaves items with this reason to people).
PERSON_CALLBACK = "Call time limit reached: a person from the care team calls the patient back"


def _person_callback(state: CallState) -> None:
    state.end_call(OutcomeStatus.CALLBACK_REQUESTED, "HUMAN_CALLBACK_SCHEDULED", PERSON_CALLBACK)


def time_limit_reached(state: CallState, tools: CallTools) -> str:
    """The call hit its time limit. The agent says it cannot hold any longer and the patient
    chooses when a person from the care team calls them back; with no free time (or no call
    calendar) the call ends and a person arranges the time."""
    state.time_limited = True
    planner = tools.calls
    state.offered_call_dates = planner.next_call_dates(2) if planner is not None else []
    if not state.offered_call_dates:
        _person_callback(state)
        return tools.say(state, "time_limit_close")
    state.step = CallStep.CALLBACK_DATE
    state.choices = _date_choices(state)
    return tools.say(state, "time_limit_offer", dates=_dates_text(state))


def _end_with_callback(state: CallState, tools: CallTools) -> str:
    state.end_call(
        OutcomeStatus.CALLBACK_REQUESTED, "CALLBACK_SCHEDULED", "Call back at a better time"
    )
    return tools.say(state, "callback_ok")


def _count(free: int) -> str:
    """How many of the agent's 10-minute call slots are free that day (not appointments)."""
    return f"{free} free call {'slot' if free == 1 else 'slots'}"


def _dates_text(state: CallState) -> str:
    return "; ".join(
        f"{day_words(offer.day)} ({_count(offer.free_count)})" for offer in state.offered_call_dates
    )


def _date_choices(state: CallState) -> list[Choice]:
    return [
        Choice(f"{offer.day.day} {offer.day:%b}: {_count(offer.free_count)}",
               day_words(offer.day), "call_date")
        for offer in state.offered_call_dates
    ]


def _time_choices(state: CallState) -> list[Choice]:
    return [
        Choice(clock_time(moment), clock_time(moment), "call_time")
        for moment in state.offered_call_times
    ]


def offer_call_dates(state: CallState, utterance: str, tools: CallTools) -> str:
    """The patient asked to be called later. A named time is kept; otherwise they choose."""
    planner = tools.calls
    if not state.pick_date_first or planner is None or planner.names_a_time(utterance):
        return _end_with_callback(state, tools)
    state.offered_call_dates = planner.next_call_dates(2)
    if not state.offered_call_dates:
        return _end_with_callback(state, tools)  # calendar full: a person arranges it
    state.step = CallStep.CALLBACK_DATE
    state.choices = _date_choices(state)
    return tools.say(state, "offer_call_dates", dates=_dates_text(state))


def handle_callback_date(state: CallState, utterance: str, tools: CallTools) -> str:
    index = pick_day(utterance, [offer.day for offer in state.offered_call_dates])
    if index is None:
        state.choices = _date_choices(state)
        return tools.say(state, "call_date_retry", dates=_dates_text(state))
    chosen = state.offered_call_dates[index]
    state.offered_call_times = list(chosen.times)
    state.step = CallStep.CALLBACK_TIME
    state.choices = _time_choices(state)
    times = ", ".join(clock_time(moment) for moment in chosen.times)
    return tools.say(state, "offer_call_times", day=day_words(chosen.day), times=times)


def handle_callback_time(state: CallState, utterance: str, tools: CallTools) -> str:
    index = pick_time(utterance, state.offered_call_times)
    if index is None:
        day = state.offered_call_times[0].date() if state.offered_call_times else None
        state.choices = _time_choices(state)
        times = ", ".join(clock_time(moment) for moment in state.offered_call_times)
        return tools.say(
            state, "call_time_retry", day=day_words(day) if day else "", times=times
        )
    state.chosen_callback_at = state.offered_call_times[index]
    when = written_moment(state.chosen_callback_at)
    if state.time_limited:
        _person_callback(state)
        return tools.say(state, "person_callback_booked", when=when)
    state.end_call(OutcomeStatus.CALLBACK_REQUESTED, "CALLBACK_SCHEDULED", CHOSEN_CALLBACK)
    return tools.say(state, "callback_booked", when=when)
