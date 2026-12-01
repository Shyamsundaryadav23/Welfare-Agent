from types import SimpleNamespace
from app.chat.service import ChatService
from app.retrieval.store import Passage


class _Scalars:
    def __init__(self, value): self.value = value
    def all(self): return [self.value]


class _DB:
    def __init__(self, scheme): self.scheme = scheme
    def scalar(self, statement): return self.scheme


def _passage():
    return Passage(
        chunk_id="retrieved:eligibility", score=0.8,
        content="Applicant must be a widow aged 40-79 and belong to a BPL household.",
        scheme_code="MYS-ignwps", scheme_name="Indira Gandhi National Widow Pension Scheme",
        source_id="source-1", source_url="https://www.myscheme.gov.in/schemes/ignwps",
        source_type="myscheme_portal", verification_status="candidate", collected_at=None,
        document_title="Eligibility", field="eligibility_text", page_start=None,
        page_end=None, char_start=0, char_end=70,
    )


def test_missing_retrieved_facets_are_supplemented_from_same_scheme_catalogue():
    source = SimpleNamespace(
        source_type="myscheme_portal", verification_status="candidate",
        url="https://www.myscheme.gov.in/schemes/ignwps", id="source-1", retrieved_at=None,
    )
    scheme = SimpleNamespace(
        scheme_code="MYS-ignwps", name="Indira Gandhi National Widow Pension Scheme",
        sources=[source], review_status="candidate",
        eligibility_text="Widows aged 40-79 in BPL households.",
        benefits="Rs.300 monthly for widows aged 40-79; Rs.500 for persons aged 80 and above.",
        documents_text="Husband's death certificate and BPL card.",
        application_process="Apply through UMANG after mobile OTP login.",
    )
    service = ChatService.__new__(ChatService)
    service.db = _DB(scheme)
    question = (
        "For Indira Gandhi National Widow Pension Scheme, explain eligibility, benefits, "
        "required documents and application process."
    )
    reply = service._answer_from_passages(question, "en", [_passage()], "unverified", "scheme_info", [])
    assert reply.meta["answer_mode"] == "facet_evidence_extract"
    assert set(reply.meta["catalogue_supplemented_facets"]) == {"benefits", "documents", "application"}
    assert "Rs.300 monthly" in reply.text and "Rs.500" in reply.text
    assert "Husband's death certificate" in reply.text
    assert "UMANG" in reply.text
    assert len(reply.citations) == 4
    assert {citation["scheme_code"] for citation in reply.citations} == {"MYS-ignwps"}


def test_missing_catalogue_field_is_reported_as_absent_not_just_not_retrieved():
    source = SimpleNamespace(source_type="myscheme_portal", verification_status="candidate", url="https://example.gov.in", id="s1", retrieved_at=None)
    scheme = SimpleNamespace(
        scheme_code="MYS-ignwps", name="Indira Gandhi National Widow Pension Scheme",
        sources=[source], review_status="candidate", eligibility_text="Widows aged 40-79.",
        benefits=None, documents_text=None, application_process=None,
    )
    service = ChatService.__new__(ChatService)
    service.db = _DB(scheme)
    question = "For Indira Gandhi National Widow Pension Scheme, explain eligibility, benefits, documents and application process."
    reply = service._answer_from_passages(question, "en", [_passage()], "unverified", "scheme_info", [])
    assert reply.meta["answer_mode"] == "partial_evidence_extract"
    assert reply.meta["catalogue_unavailable_facets"] == ["benefits", "documents", "application"]
    assert "stored catalogue record does not contain" in reply.text.lower()
