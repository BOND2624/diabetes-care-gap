"""The pack offers exactly the four care gaps the use case names, in its words."""

from app.outreach.pack import load_pack

USE_CASE_GAPS = {
    "A1c": "HbA1c test",
    "Eye": "Retinal examination",
    "KED": "Kidney screening",
    "PCP": "Primary-care follow-up",
}


def test_care_gap_types_match_the_use_case_exactly() -> None:
    assert load_pack().care_gap_types == USE_CASE_GAPS


def test_seeded_patients_only_have_use_case_gaps() -> None:
    patients = load_pack().synthetic_patients()
    codes = {code for patient in patients for code, _ in patient["care_gaps"]}
    assert codes == set(USE_CASE_GAPS)


def test_every_gap_has_spoken_words_in_every_language() -> None:
    pack = load_pack()
    for words in pack.gap_plain_words.values():
        assert set(words) == set(USE_CASE_GAPS)
