"""Each care gap follows its own timetable in the one hospital: not the same slots for all."""

from datetime import date, time

from app.domains.diabetes_care_gaps.seed.synthetic_slots import build_synthetic_slots


def test_each_care_gap_has_its_own_days_and_times() -> None:
    slots = build_synthetic_slots(date(2030, 1, 6))  # from Monday 7 January 2030, three weeks
    by_service: dict[str, set[tuple[int, time]]] = {}
    for slot in slots:
        weekday = slot["appointment_date"].weekday()
        by_service.setdefault(slot["service"], set()).add((weekday, slot["start_time"]))

    eye_days = {weekday for weekday, _ in by_service["eye_exam"]}
    kidney_days = {weekday for weekday, _ in by_service["kidney_lab"]}
    lab_times = {start for _, start in by_service["hba1c_lab"]}
    assert eye_days == {1, 3}  # Tuesday and Thursday only
    assert kidney_days == {0, 2, 4}  # Monday, Wednesday, Friday
    assert max(lab_times) == time(10, 30)  # the lab works mornings
    assert all(weekday < 5 for service in by_service.values() for weekday, _ in service)
    # Not every care gap has a slot at every time: e.g. Tuesday 08:30 is the lab's only.
    tuesday_830 = {s["service"] for s in slots if s["appointment_date"] == date(2030, 1, 8)
                   and s["start_time"] == time(8, 30)}
    assert tuesday_830 == {"hba1c_lab"}
