from app.chat import guards
from app.chat.service import ChatService
from app.retrieval.store import Passage


def _passage(field: str, content: str) -> Passage:
    return Passage(
        chunk_id=f"test:{field}", score=1.0, content=content,
        scheme_code="MYS-test", scheme_name="Test Scheme",
        source_id="source-1", source_url="https://example.gov.in/test",
        source_type="myscheme_portal", verification_status="candidate",
        collected_at=None, document_title=f"Test Scheme — {field}",
        field=field, page_start=None, page_end=None, char_start=0, char_end=len(content),
    )


def test_fully_covered_multi_facet_query_uses_source_sections_without_llm():
    service = ChatService.__new__(ChatService)
    question = "Explain the documents and application process for Test Scheme."
    passages = [
        _passage("documents_text", "Submit the death certificate and BPL card."),
        _passage("application_process", "Apply through the official portal and submit the form."),
    ]
    reply = service._answer_from_passages(question, "en", passages, "unverified", "scheme_info", [])
    assert reply.meta["answer_mode"] == "facet_evidence_extract"
    assert "Submit the death certificate and BPL card." in reply.text
    assert "Apply through the official portal and submit the form." in reply.text
    assert "does not provide" not in reply.text.lower()
    assert len(reply.citations) == 2


def test_conditioned_amount_guard_rejects_flattened_age_band_amounts():
    evidence = (
        "Widows aged 40-79 receive Rs. 300 per month. "
        "Persons aged 80-99 receive Rs. 500 per month."
    )
    answer = "Widows aged 40-79 receive Rs. 300 to Rs. 500 per month."
    assert guards.conditioned_amount_mismatch(answer, evidence)


def test_conditioned_amount_guard_allows_correctly_separated_age_bands():
    evidence = (
        "Widows aged 40-79 receive Rs. 300 per month. "
        "Persons aged 80-99 receive Rs. 500 per month."
    )
    answer = "Widows aged 40-79 receive Rs. 300; persons aged 80-99 receive Rs. 500."
    assert not guards.conditioned_amount_mismatch(answer, evidence)
