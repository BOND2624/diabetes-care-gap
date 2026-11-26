from app.outreach.outcome_catalog import OUTCOME_CODES
from app.outreach.pack import load_pack


def test_pack_loads_by_name_from_config() -> None:
    assert load_pack().name == "diabetes_care_gaps"


def test_seed_has_at_least_100_patients_all_synthetic() -> None:
    patients = load_pack().synthetic_patients()
    assert len(patients) >= 100
    assert all(patient["phone_number"].startswith("+1555") for patient in patients)
    assert len({patient["patient_id"] for patient in patients}) == len(patients)


def test_seed_is_reproducible() -> None:
    pack = load_pack()
    assert pack.synthetic_patients() == pack.synthetic_patients()


def test_every_barrier_type_has_a_code() -> None:
    codes = {code for code, *_ in OUTCOME_CODES}
    for barrier in (
        "TRANSPORTATION",
        "COST",
        "SCHEDULING",
        "MEDICATION_ACCESS",
        "HEALTH_LITERACY",
        "LANGUAGE",
    ):
        assert f"BARRIER_{barrier}" in codes


def test_every_care_gap_has_spoken_words_in_every_language() -> None:
    pack = load_pack()
    for words in pack.gap_plain_words.values():
        assert set(words) == set(pack.care_gap_types)
