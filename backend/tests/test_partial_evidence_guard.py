from app.chat.service import ChatService
from app.retrieval.store import Passage


def _passage(field: str, content: str) -> Passage:
    return Passage(
        chunk_id=f"test:{field}", score=1.0, content=content,
        scheme_code="MYS-test", scheme_name="Test Scheme",
        source_id="source-1", source_url="https://example.gov.in/test",
        source_type="myscheme_portal", verification_status="candidate",
        collected_at=None, document_title=f"Test Scheme — {field}",
        field=field, page_start=None, page_end=None, char_start=0,
        char_end=len(content),
    )


def test_missing_requested_facets_bypass_llm_and_are_disclosed():
    service = ChatService.__new__(ChatService)
    question = (
        "For Test Scheme, explain eligibility, benefits, required documents "
        "and application process."
    )
    passages = [
        _passage("eligibility_text", "Applicants must be residents."),
        _passage("benefits", "The scheme provides financial assistance."),
    ]

    reply = service._answer_from_passages(
        question, "en", passages, "unverified", "scheme_info", []
    )

    assert reply.meta["answer_mode"] == "partial_evidence_extract"
    assert reply.meta["llm_skipped_reason"] == "requested_facets_missing"
    assert set(reply.meta["missing_requested_facets"]) == {"documents", "application"}
    assert "Applicants must be residents." in reply.text
    assert "The scheme provides financial assistance." in reply.text
    assert "Documents" in reply.text
    assert "Application process" in reply.text
    assert "I cannot confirm those details" in reply.text
    assert len(reply.citations) == 2


def test_missing_facet_response_does_not_invent_documents_or_application_steps():
    service = ChatService.__new__(ChatService)
    question = (
        "Explain eligibility, benefits, documents and how to apply for Test Scheme."
    )
    passages = [_passage("eligibility_text", "Applicants must be residents.")]

    reply = service._answer_from_passages(
        question, "en", passages, "unverified", "scheme_info", []
    )

    assert "proof of identity" not in reply.text.lower()
    assert "visit the office" not in reply.text.lower()
    assert "Documents" in reply.text
    assert "Application process" in reply.text
    assert reply.meta["answer_mode"] == "partial_evidence_extract"
