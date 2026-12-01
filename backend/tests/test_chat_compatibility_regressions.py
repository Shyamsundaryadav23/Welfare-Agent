from app.chat import guards, prompts, text


def test_query_rewrite_prompt_and_schema_are_available():
    system = prompts.system_prompt(
        prompts.QUERY_REWRITE_SYSTEM, "en"
    )

    assert "fixed" in system

    assert prompts.QUERY_REWRITE_SCHEMA["required"] == [
        "queries"
    ]

    assert (
        prompts.QUERY_REWRITE_SCHEMA
        ["properties"]["queries"]["maxItems"] == 3
    )


def test_material_exception_guard_requires_accident_waiting_question_and_source_exception():
    evidence = (
        "Death (due to any cause other than accident) "
        "occurring during the first 30 days is not covered."
    )

    question = (
        "Does the first 30-day waiting period apply "
        "to accidental death?"
    )

    assert guards.omits_material_exception(
        "Death benefit is not available during the first 30 days.",
        evidence,
        question,
    )

    assert not guards.omits_material_exception(
        "The first 30-day exclusion applies to deaths "
        "other than accidental deaths.",
        evidence,
        question,
    )

    assert guards.contradicts_material_exception(
        "The first 30-day waiting period applies even "
        "in case of an accident.",
        evidence,
        question,
    )

    assert not guards.contradicts_material_exception(
        "The exclusion concerns deaths other than accidental deaths.",
        evidence,
        question,
    )


def test_material_exception_guard_does_not_trigger_without_explicit_scope():
    evidence = (
        "Death (due to any cause other than accident) "
        "occurring during the first 30 days is not covered."
    )

    assert not guards.omits_material_exception(
        "The waiting period applies.",
        evidence,
        "What is the waiting period?",
    )

    assert not guards.contradicts_material_exception(
        "The waiting period applies.",
        evidence,
        "What is the waiting period?",
    )


def test_official_source_candidate_translation_exists_in_both_languages():
    assert "official-source" in text.t(
        "official_source_candidate", "en"
    )

    assert "समीक्षा" in text.t(
        "official_source_candidate", "hi"
    )