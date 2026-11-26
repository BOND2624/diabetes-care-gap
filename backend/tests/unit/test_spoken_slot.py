from datetime import date, time

from app.conversation.adapters.database_scheduler import spoken_slot


def test_spoken_slot_reads_day_date_time_and_location() -> None:
    spoken = spoken_slot(date(2026, 11, 12), time(10, 30), "Northside Primary Care")
    assert spoken == "Thursday, November 12th at 10:30 in the morning, at Northside Primary Care"


def test_offered_times_at_one_place_name_the_place_once() -> None:
    from app.conversation.nodes.navigation import spoken_choices

    texts = [
        "Friday, November 27th at 2 in the afternoon, at Northside Primary Care",
        "Monday, November 30th at 9 in the morning, at Northside Primary Care",
    ]
    assert spoken_choices(texts) == (
        "Friday, November 27th at 2 in the afternoon, or Monday, November 30th at 9 in the "
        "morning, both at Northside Primary Care"
    )
    assert spoken_choices(texts[:1]) == texts[0]
    mixed = [texts[0], "Monday, November 30th at 9 in the morning, at Another Clinic"]
    assert spoken_choices(mixed) == "; or ".join(mixed)
