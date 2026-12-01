"""Which offered day or time the patient chose: only from their own words, never guessed."""

from datetime import date, datetime

import pytest

from app.conversation.nodes.picking import day_conflict, pick_day, pick_time

TIMES = [datetime(2026, 12, 3, hour) for hour in (9, 11, 14, 15)]
DAYS = [date(2026, 12, 3), date(2026, 12, 8)]  # Thursday the 3rd, Tuesday the 8th


@pytest.mark.parametrize(
    ("said", "chosen"),
    [
        ("Three in the afternoon.", 15),
        ("3 pm", 15),
        ("at three", 15),
        ("two in the afternoon", 14),
        ("eleven in the morning", 11),
        ("the 9 o'clock one", 9),
        ("2:00 PM", 14),
        ("the last one", 15),
        ("the second one", 11),
    ],
)
def test_a_time_the_patient_says_is_the_one_chosen(said: str, chosen: int) -> None:
    index = pick_time(said, TIMES)
    assert index is not None and TIMES[index].hour == chosen


@pytest.mark.parametrize(
    "said",
    [
        "Yes.",
        "whatever you think is best",
        "I'd like one",
        # The 1 Dec call: "the third" here is a date, not the third time on the list (2 PM).
        "Tuesday the third works.",
    ],
)
def test_no_time_is_chosen_from_words_that_name_none(said: str) -> None:
    assert pick_time(said, TIMES) is None


def test_a_weekday_and_a_date_that_disagree_choose_no_day_and_are_asked_about() -> None:
    assert pick_day("Tuesday the third works.", DAYS) is None
    assert day_conflict("Tuesday the third works.", DAYS) == (date(2026, 12, 3), date(2026, 12, 8))


@pytest.mark.parametrize(
    ("said", "chosen"),
    [
        ("Thursday the third", date(2026, 12, 3)),
        ("the third", date(2026, 12, 3)),
        ("Tuesday", date(2026, 12, 8)),
        ("the 8th", date(2026, 12, 8)),
        ("the second one", date(2026, 12, 8)),
    ],
)
def test_a_day_the_patient_says_is_the_one_chosen(said: str, chosen: date) -> None:
    index = pick_day(said, DAYS)
    assert index is not None and DAYS[index] == chosen
    assert day_conflict(said, DAYS) is None
