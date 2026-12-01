import pytest

from app.agents.interpretation import (
    EXTRACTION_SCHEMA, InterpretationFailed, LLMExtraction, SYSTEM_PROMPT, ground_and_validate, interpret_text,
)
from app.agents.llm import LLMInvalidOutput, LLMUnavailable
from app.core.attributes import ATTRIBUTES
from tests.agent_helpers import FakeLLM, UNAVAILABLE

TEXT = "I lost my job, and my annual family income decreased from ₹3.5 lakh to ₹2 lakh."


def ch(attribute, new, old=None, evidence="x"):
    return {"attribute": attribute, "old_value": old, "new_value": new, "evidence": evidence}


GOOD = {"changes": [ch("employment_status", "unemployed", None, "I lost my job"),
                    ch("annual_household_income", 200000, 350000, "annual family income decreased from ₹3.5 lakh to ₹2 lakh")],
        "ambiguities": []}


def interp(*responses, text=TEXT):
    llm = FakeLLM(*responses)
    return interpret_text(llm, text), llm


def test_spec_example_is_extracted_into_schema_fields():
    r, llm = interp(GOOD)
    assert [(c.attribute, c.old_stated, c.new) for c in r.changes] == [("employment_status", None, "unemployed"),
                                                                       ("annual_household_income", 350000, 200000)]
    assert r.attempts == 1 and r.model == "fake-model" and r.unsupported == [] and r.rejected == []
    assert r.changes[0].evidence == "I lost my job"


def test_prompt_and_schema_given_to_the_model():
    _, llm = interp(GOOD)
    call = llm.calls[0]
    assert TEXT in call["user"] and call["schema"] is EXTRACTION_SCHEMA
    for name in ATTRIBUTES:
        assert f"- {name} (" in SYSTEM_PROMPT                                  # the model sees the real attribute vocabulary
    assert "Never guess previous values" in SYSTEM_PROMPT and "Do not output dates" in SYSTEM_PROMPT
    assert "lakh" in SYSTEM_PROMPT and "verbatim" in SYSTEM_PROMPT


def test_multi_attribute_event_with_booleans_enums_and_normalisation():
    text = "I stopped studying, now I'm Unemployed and my age is 61 and I moved to a rural area"
    resp = {"changes": [ch("is_student", False, None, "I stopped studying"), ch("employment_status", "Unemployed", None, "now I'm Unemployed"),
                        ch("age", 61.0, None, "my age is 61"), ch("residence_type", " RURAL ", None, "moved to a rural area")], "ambiguities": []}
    r, _ = interp(resp, text=text)
    got = {c.attribute: c.new for c in r.changes}
    assert got == {"is_student": False, "employment_status": "unemployed", "age": 61, "residence_type": "rural"}
    assert isinstance(got["age"], int) and r.rejected == []


@pytest.mark.parametrize("change,code", [
    (ch("annual_household_income", 250000, None, "income decreased from ₹3.5 lakh to ₹2 lakh"), "VALUE_NOT_IN_MESSAGE"),     # invented new value
    (ch("annual_household_income", 200000, 400000, "decreased from ₹3.5 lakh to ₹2 lakh"), "VALUE_NOT_IN_MESSAGE"),           # invented old value
    (ch("annual_household_income", 200000, None, "my salary was cut in half"), "EVIDENCE_NOT_IN_MESSAGE"),                    # quote not in text
    (ch("annual_household_income", "lots", None, "annual family income"), "INVALID_VALUE"),
    (ch("annual_household_income", -5, None, "annual family income"), "INVALID_VALUE"),
    (ch("annual_household_income", None, None, "annual family income"), "INVALID_VALUE"),
    (ch("gender", "robot", None, "I lost my job"), "INVALID_VALUE"),
    (ch("is_student", "yes", None, "I lost my job"), "INVALID_VALUE"),
    (ch("annual_household_income", 200000, 200000, "to ₹2 lakh"), "OLD_EQUALS_NEW"),
    (ch("annual_household_income", 200000, "x", "to ₹2 lakh"), "INVALID_OLD_VALUE"),
])
def test_ungrounded_or_invalid_changes_are_rejected(change, code):
    r, _ = interp({"changes": [change], "ambiguities": []})
    assert r.changes == [] and r.rejected == [{"attribute": change["attribute"], "code": code}]


def test_unsupported_attributes_are_reported_not_accepted():
    r, _ = interp({"changes": [ch("favourite_colour", "blue", None, "I lost my job"), ch("employment_status", "unemployed", None, "I lost my job")], "ambiguities": []})
    assert r.unsupported == ["favourite_colour"] and [c.attribute for c in r.changes] == ["employment_status"]


def test_duplicate_attribute_handling():
    same = ch("employment_status", "unemployed", None, "I lost my job")
    r, _ = interp({"changes": [same, same], "ambiguities": []})
    assert len(r.changes) == 1 and r.rejected == []
    r, _ = interp({"changes": [same, ch("employment_status", "employed", None, "I lost my job")], "ambiguities": []})
    assert len(r.changes) == 1 and r.rejected == [{"attribute": "employment_status", "code": "CONFLICTING_VALUES_FOR_ATTRIBUTE"}]


def test_ambiguity_notes_are_sanitised_and_kept():
    r, _ = interp({"changes": [], "ambiguities": ["Is   the\nincome  monthly or annual? " + "z" * 400, "   "]})
    assert len(r.ambiguities) == 1 and "\n" not in r.ambiguities[0] and len(r.ambiguities[0]) <= 200


def test_model_cannot_smuggle_dates_or_extra_fields():
    smuggle = {**GOOD, "effective_date": "2025-01-01"}
    with pytest.raises(InterpretationFailed):
        interpret_text(FakeLLM(smuggle), TEXT)                                   # extra keys are forbidden by the schema model
    with pytest.raises(Exception):
        LLMExtraction.model_validate({"changes": [{**ch("age", 1), "date": "x"}], "ambiguities": []})


@pytest.mark.parametrize("bad", [{"changes": "none", "ambiguities": []}, {"changes": [{"attribute": "age"}], "ambiguities": []},
                                 {"ambiguities": [1, 2, 3, 4, 5, 6]}, {"changes": [ch("age", 1, None, "e")] * 11, "ambiguities": []}])
def test_invalid_structure_is_retried_once_with_feedback_then_fails(bad):
    llm = FakeLLM(bad)
    with pytest.raises(InterpretationFailed):
        interpret_text(llm, TEXT)
    assert len(llm.calls) == 2 and "previous output was rejected" in llm.calls[1]["user"] and "previous output" not in llm.calls[0]["user"]


def test_recovery_on_second_attempt():
    r, llm = interp({"changes": "garbage"}, GOOD)
    assert r.attempts == 2 and len(r.changes) == 2 and len(llm.calls) == 2
    r, llm = interp(LLMInvalidOutput("model did not return valid JSON"), GOOD)
    assert r.attempts == 2


def test_unavailable_model_propagates_immediately():
    llm = FakeLLM(UNAVAILABLE)
    with pytest.raises(LLMUnavailable):
        interpret_text(llm, TEXT)
    assert len(llm.calls) == 1                                                   # no pointless retries against a dead model


def test_no_raw_model_output_is_kept():
    r, _ = interp(GOOD)
    d = r.to_dict()
    assert set(d) == {"changes", "unsupported", "rejected", "ambiguities", "attempts", "model", "prompt_version"}
    assert d["prompt_version"] == "extract-v1"


def test_ground_and_validate_is_pure_and_reusable():
    ext = LLMExtraction.model_validate(GOOD)
    a, b = ground_and_validate(ext, TEXT), ground_and_validate(ext, TEXT)
    assert a.to_dict() == b.to_dict()


def test_affected_scheme_request_is_not_misread_as_receiving_schemes_change():
    text = ("My annual household income has changed from ₹3,00,000 to ₹5,00,000. "
            "Please show me which scheme assessments might be affected.")
    response = {"changes": [
        ch("annual_household_income", 500000, 300000, "income has changed from ₹3,00,000 to ₹5,00,000"),
        ch("receiving_schemes", ["PM Kisan"], None, "which scheme assessments might be affected"),
    ], "ambiguities": []}
    result = ground_and_validate(LLMExtraction.model_validate(response), text)
    assert [(change.attribute, change.new, change.old_stated) for change in result.changes] == [
        ("annual_household_income", 500000, 300000)
    ]
    assert result.rejected == [{"attribute": "receiving_schemes", "code": "NO_EXPLICIT_RECEIVING_SCHEME_STATEMENT"}]


def test_explicit_current_scheme_receipt_can_be_recorded():
    text = "I currently receive PM Kisan benefits."
    response = {"changes": [ch("receiving_schemes", ["PM Kisan"], None, text)], "ambiguities": []}
    result = ground_and_validate(LLMExtraction.model_validate(response), text)
    assert [(change.attribute, change.new) for change in result.changes] == [("receiving_schemes", ["PM Kisan"])]
    assert result.rejected == []


def test_explicitly_receiving_no_schemes_can_be_recorded_as_empty_list():
    text = "I am not currently receiving any government scheme benefits."
    response = {"changes": [ch("receiving_schemes", [], None, text)], "ambiguities": []}
    result = ground_and_validate(LLMExtraction.model_validate(response), text)
    assert [(change.attribute, change.new) for change in result.changes] == [("receiving_schemes", [])]


def test_question_about_currently_receiving_schemes_is_not_profile_update():
    text = "Which government schemes am I currently receiving?"
    response = {"changes": [ch("receiving_schemes", [], None, text)], "ambiguities": []}
    result = ground_and_validate(LLMExtraction.model_validate(response), text)
    assert result.changes == []
    assert result.rejected == [{"attribute": "receiving_schemes", "code": "NO_EXPLICIT_RECEIVING_SCHEME_STATEMENT"}]


def test_impact_analysis_request_does_not_require_citizen_to_name_affected_schemes():
    text = ("My annual household income has changed from ₹3,00,000 to ₹5,00,000. "
            "Please show me which scheme assessments might be affected.")
    response = {"changes": [ch("annual_household_income", 500000, 300000,
                               "income has changed from ₹3,00,000 to ₹5,00,000")],
                "ambiguities": ["The message does not specify which schemes might be affected.",
                                "Please confirm whether this is annual or monthly income."]}
    result = ground_and_validate(LLMExtraction.model_validate(response), text)
    assert [change.attribute for change in result.changes] == ["annual_household_income"]
    assert result.ambiguities == ["Please confirm whether this is annual or monthly income."]
