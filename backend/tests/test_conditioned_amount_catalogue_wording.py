from app.chat import guards


def test_conditioned_amount_guard_handles_real_catalogue_age_wording():
    evidence = (
        "A pension of Rs.300/- per month is provided to Widows between "
        "40 years and 79 years. For persons who are 80 years and above "
        "the pension is Rs.500/- per month."
    )
    flattened_answer = (
        "The scheme provides a monthly pension of Rs.300 to Rs.500 "
        "to widows of poor families (BPL) who are between 40 and 79 years old."
    )
    separated_answer = (
        "Widows between 40 and 79 years receive Rs.300 per month. "
        "Persons aged 80 years and above receive Rs.500 per month."
    )

    assert guards.conditioned_amount_mismatch(flattened_answer, evidence)
    assert not guards.conditioned_amount_mismatch(separated_answer, evidence)
