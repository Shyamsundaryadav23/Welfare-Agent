import ast
import pathlib
from datetime import datetime, timezone

import pytest
from sqlalchemy import func, select, text
from app.retrieval.chunking import chunk_faq_text

from app.agents.llm import LLMInvalidOutput
from app.core.enums import ReviewStatus as RS
from app.models import DocumentChunk, EligibilityRule, Scheme, SchemeSource, SourceDocument
from app.retrieval import store
from app.retrieval.answer import NO_DOCS_TEXT, NO_EVIDENCE_TEXT, answer_question
from app.retrieval.chunking import chunk_text
from app.retrieval.embeddings import EmbeddingUnavailable, HashingEmbedder, OllamaEmbedder, SentenceTransformerEmbedder, cosine, get_embedder
from app.retrieval.extract import ExtractionError, extract_text
from tests.agent_helpers import ExplodingLLM, FakeLLM, UNAVAILABLE, make_pdf

PENSION = ("Applicants must be 60 years of age or above. The annual family income must not exceed Rs 2,00,000. "
           "The applicant should hold a valid BPL card issued by the state government.")
FARM = "Farmers owning up to 2 hectares of agricultural land can receive a subsidy of 50 percent on tractors."


@pytest.fixture
def corpus(db, embedder, make_scheme, make_source):
    s1, s2 = make_scheme(code="PENSION", name="Old Age Pension"), make_scheme(code="FARM", name="Tractor Subsidy")
    src1 = make_source(s1, retrieved_at=datetime(2025, 3, 4, tzinfo=timezone.utc))
    src2 = make_source(s2)
    for src, body in ((src1, PENSION), (src2, FARM)):
        doc = extract_text(body.encode(), "text/plain")
        store.ingest_document(db, src, doc, embedder, title=f"{src.scheme_id} text", field="eligibility_text", collected_at=src.retrieved_at)
    db.commit()
    return {"PENSION": (s1, src1), "FARM": (s2, src2)}


# --- extraction ------------------------------------------------------------------------------------------------------
def test_extract_plain_html_and_markdown():
    assert extract_text(b"Line one\r\n\r\n\r\n\r\nLine two  with   spaces", "text/plain").text == "Line one\n\nLine two with spaces"
    html = b"<html><head><title>x</title><style>p{color:red}</style></head><body><script>alert(1)</script><h1>Rules</h1><p>Age 60+</p><li>BPL card</li></body></html>"
    d = extract_text(html, "text/html")
    assert "alert" not in d.text and "color" not in d.text and "Rules" in d.text and "Age 60+" in d.text and "\n" in d.text
    assert extract_text(b"# Title\n\nbody", "text/markdown").method == "text"


def test_extract_pdf_with_page_spans():
    d = extract_text(make_pdf(["Alpha page one text", "Beta page two text"]), "application/pdf")
    assert d.page_count == 2 and d.method == "pypdf"
    assert [s.page for s in d.pages] == [1, 2]
    assert d.text[d.pages[0].start:d.pages[0].end] == "Alpha page one text" and d.text[d.pages[1].start:d.pages[1].end] == "Beta page two text"
    assert extract_text(make_pdf(["x y z"]), "text/plain").method == "pypdf"          # sniffed from bytes, not trusted from header


@pytest.mark.parametrize("data,mt,msg", [
    (b"", "text/plain", "empty"), (b"x" * (5 * 1024 * 1024 + 1), "text/plain", "limit"),
    (b"\x00\x01", "application/octet-stream", "unsupported media type"), (b"data", "image/png", "unsupported media type"),
    (make_pdf(["", ""]), "application/pdf", "no extractable text"), (b"   \n\t ", "text/plain", "no text"),
    (b"<html><script>x()</script></html>", "text/html", "no text"), (b"%PDF-1.4 garbage", "application/pdf", "could not read PDF"),
])
def test_extract_rejects_bad_input(data, mt, msg):
    with pytest.raises(ExtractionError, match=msg):
        extract_text(data, mt)


# --- chunking --------------------------------------------------------------------------------------------------------
def test_chunk_offsets_round_trip_and_size_limits():
    text_ = " ".join(f"Sentence number {i} explains an eligibility condition." for i in range(80))
    cs = chunk_text(text_, max_chars=300, overlap=50)
    assert len(cs) > 5 and all(text_[c.char_start:c.char_end] == c.text for c in cs)
    assert all(len(c.text) <= 300 for c in cs) and [c.index for c in cs] == list(range(len(cs)))
    assert cs[0].char_start == 0 and cs[-1].char_end == len(text_)
    for a, b in zip(cs, cs[1:]):
        assert b.char_start < a.char_end and b.char_start > a.char_start       # overlap, always progressing


def test_chunk_prefers_sentence_boundaries_and_handles_edge_cases():
    t = "First sentence is here. " * 20
    assert all(c.text.endswith(".") for c in chunk_text(t, max_chars=100, overlap=10)[:-1])
    assert chunk_text("") == [] and chunk_text("   \n ") == []
    assert len(chunk_text("short", max_chars=100, overlap=10)) == 1
    assert len(chunk_text("x" * 1000, max_chars=100, overlap=10)) >= 10          # no whitespace at all: hard split still terminates
    for bad in (dict(max_chars=10), dict(max_chars=100, overlap=60), dict(max_chars=100, overlap=-1)):
        with pytest.raises(ValueError):
            chunk_text("abc", **bad)


def test_chunk_page_numbers():
    d = extract_text(make_pdf(["Page one has some words " * 6, "Page two has other words " * 6]), "application/pdf")
    cs = chunk_text(d.text, max_chars=120, overlap=20, spans=d.pages)
    assert cs[0].page_start == 1 and cs[-1].page_end == 2 and {c.page_start for c in cs} == {1, 2}
    assert all(c.page_start == c.page_end for c in cs)                      # a chunk never straddles two pages
    spans = {sp.page: sp for sp in d.pages}
    assert all(spans[c.page_start].start <= c.char_start and c.char_end <= spans[c.page_start].end for c in cs)   # offsets inside the page
    assert [c.index for c in cs] == list(range(len(cs)))
    one_chunk_per_page = chunk_text(d.text, max_chars=800, overlap=100, spans=d.pages)
    assert [(c.page_start, c.text[:4]) for c in one_chunk_per_page] == [(1, "Page"), (2, "Page")]
    

def test_faq_chunking_keeps_questions_with_answers_and_offsets():
    text = (
        "What is APY?\n\n"
        "APY is a pension scheme for eligible subscribers.\n\n"
        "Who can subscribe?\n\n"
        "Individuals aged 18 to 40 can subscribe.\n\n"
        "When does pension begin?\n\n"
        "The pension begins at age 60."
    )

    chunks = chunk_faq_text(text, max_chars=300, overlap=30)

    assert len(chunks) == 3

    assert "What is APY?" in chunks[0].text
    assert "pension scheme" in chunks[0].text

    assert "Who can subscribe?" in chunks[1].text
    assert "aged 18 to 40" in chunks[1].text

    assert "When does pension begin?" in chunks[2].text
    assert "age 60" in chunks[2].text

    assert all(
        text[c.char_start:c.char_end] == c.text
        for c in chunks
    )
    assert [c.index for c in chunks] == list(range(len(chunks)))


def test_faq_chunking_splits_long_answers_without_crossing_questions():
    long_answer = (
        "The subscriber can make contributions through the "
        "applicable payment frequency and auto debit facility. "
    ) * 50

    text = (
        "What happens when a contribution is delayed?\n\n"
        + long_answer
        + "\n\n"
        "What happens when the account has insufficient balance?\n\n"
        "The contribution may be recovered later with overdue interest."
    )

    second_question = text.index(
        "What happens when the account has insufficient balance?"
    )

    chunks = chunk_faq_text(text, max_chars=180, overlap=30)

    assert len(chunks) > 3
    assert all(len(c.text) <= 180 for c in chunks)

    assert all(
        text[c.char_start:c.char_end] == c.text
        for c in chunks
    )

    first_section = [
        c for c in chunks if c.char_start < second_question
    ]

    assert first_section
    assert all(c.char_end <= second_question for c in first_section)

    assert "What happens when a contribution is delayed?" in first_section[0].text

    assert [c.index for c in chunks] == list(range(len(chunks)))


def test_faq_chunking_falls_back_to_generic_for_non_faq_text():
    text = (
        "APY subscribers contribute periodically. "
        "Pension begins at age 60. "
    ) * 20

    generic = chunk_text(text, max_chars=150, overlap=20)
    faq = chunk_faq_text(text, max_chars=150, overlap=20)

    assert faq == generic



# --- embeddings --------------------------------------------------------------------------------------------------------
def test_hashing_embedder_properties():
    e = HashingEmbedder()
    a, b, c = e.embed(["annual income limit pension", "pension income limit", "tractor subsidy farmers"])
    assert e.embed(["annual income limit pension"])[0] == a                                 # deterministic
    assert abs(sum(x * x for x in a) - 1) < 1e-9 and len(a) == 384
    assert cosine(a, b) > 0.5 > cosine(a, c)
    assert e.embed([""])[0] == [0.0] * 384                                                   # no tokens -> zero vector, no crash
    assert HashingEmbedder(64).name != e.name                                                # model name encodes dim


def test_embedder_selection_and_graceful_failure():
    from app.core.config import Settings
    s = Settings(secret_key="x" * 40)
    assert get_embedder(s).name == "hashing-v2-384"
    with pytest.raises(EmbeddingUnavailable):
        get_embedder(Settings(secret_key="x" * 40, embedding_backend="nope"))
    with pytest.raises(EmbeddingUnavailable, match="not installed|could not load"):
        SentenceTransformerEmbedder("sentence-transformers/all-MiniLM-L6-v2", 384)     # optional dep absent / offline in CI


def test_ollama_embedder_checks_dimensions():
    class C:
        def embed(self, model, texts): return [[0.1] * 10 for _ in texts]
    with pytest.raises(EmbeddingUnavailable, match="384-dimensional"):
        OllamaEmbedder(C(), "m", 384).embed(["x"])


# --- ingestion & retrieval with full provenance ------------------------------------------------------------------------------
def test_chunks_preserve_all_required_metadata(db, corpus, embedder):
    (s, src) = corpus["PENSION"]
    hits = store.retrieve(db, "annual family income for old age pension", embedder, k=3, min_score=0.1)
    top = hits[0]
    assert top.scheme_code == "PENSION" and top.scheme_name == "Old Age Pension"
    assert top.source_id == str(src.id) and top.source_url == "https://example.org/PENSION" and top.source_type == "myscheme_portal"
    assert top.verification_status == "candidate" and top.collected_at.startswith("2025-03-04")
    assert top.field == "eligibility_text" and top.char_start == 0 and top.char_end == len(PENSION) and top.page_start is None
    c = top.to_citation(1)
    assert {"n", "chunk_id", "scheme_code", "source_id", "source_url", "source_type", "verification_status", "collected_at",
            "document_title", "field", "page_start", "page_end", "char_start", "char_end", "score", "snippet"} <= set(c)
    assert db.scalar(select(DocumentChunk.embedding_model)) == "hashing-v2-384"


def test_named_scheme_does_not_make_irrelevant_chunks_look_relevant(db, embedder, make_scheme, make_source):
    scheme = make_scheme(code="APY", name="Atal Pension Yojana")
    source = make_source(scheme)
    body = (
        "Rise in cost of living and inflation. Migration of earning members. "
        "The rise of the culture of the nuclear family and dignified life in old age. " * 5
        + "\n\nAfter the death of the subscriber and spouse, the nominee receives the accumulated pension wealth. " * 4
        + "\n\nDocuments required to open an account are proof of identity and proof of address."
    )
    store.ingest_document(db, source, extract_text(body.encode()), embedder,
                          title="Atal Pension Yojana official source", field="document", max_chars=150, overlap=0)
    db.commit()

    hits = store.retrieve(db, "What documents are required to open an Atal Pension Yojana account?",
                          embedder, k=5, scheme_code="APY")
    assert hits, "the relevant document requirement chunk should be retrieved"
    assert all("documents" in h.content.casefold() or "required" in h.content.casefold() for h in hits)
    assert not any("inflation" in h.content.casefold() or "nominee" in h.content.casefold() for h in hits)


def test_natural_citizen_wording_retrieves_synonymous_scheme_evidence(db, embedder, make_scheme, make_source):
    pension = make_scheme(code="PENSION_WORDING", name="Old Age Pension")
    pension_source = make_source(pension)
    store.ingest_document(
        db, pension_source,
        extract_text(
            "Applicants must submit an Aadhaar card, a BPL card and a bank passbook.".encode(),
            "text/plain",
        ),
        embedder, title="Pension documents", field="documents_text",
    )

    farm = make_scheme(code="FARM_WORDING", name="Tractor Subsidy")
    farm_source = make_source(farm)
    store.ingest_document(
        db, farm_source,
        extract_text(
            "Farmers owning up to 2 hectares can receive a subsidy of 50 percent on tractors.".encode(),
            "text/plain",
        ),
        embedder, title="Farm benefit", field="benefits",
    )
    db.commit()

    documents = store.retrieve(
        db, "What documents are required for Old Age Pension?",
        embedder, k=3, scheme_code="PENSION_WORDING",
    )
    assert documents and documents[0].field == "documents_text"
    assert "Aadhaar card" in documents[0].content

    benefits = store.retrieve(
        db, "What benefits does Tractor Subsidy give?",
        embedder, k=3, scheme_code="FARM_WORDING",
    )
    assert benefits and benefits[0].field == "benefits"
    assert "subsidy" in benefits[0].content.casefold()


def test_pdf_pages_are_cited(db, embedder, make_scheme, make_source):
    s = make_scheme(code="PDFS", name="PDF Scheme")
    src = make_source(s, stype=__import__("app.core.enums", fromlist=["SourceType"]).SourceType.CENTRAL_OFFICIAL)
    doc = extract_text(make_pdf(["Introduction to the scheme and its aims.", "Beneficiaries must hold Aadhaar-free enrolment proof and residence certificate."]), "application/pdf")
    store.ingest_document(db, src, doc, embedder, title="Guidelines.pdf", media_type="application/pdf", max_chars=70, overlap=10)
    db.commit()
    hit = store.retrieve(db, "residence certificate beneficiaries", embedder, k=1)[0]
    assert hit.page_start == 2 and hit.source_type == "central_official" and hit.document_title == "Guidelines.pdf"


def test_ingestion_is_idempotent_and_reindexes_on_model_change(db, corpus, embedder):
    (s, src) = corpus["FARM"]
    before = db.scalar(select(func.count()).select_from(DocumentChunk))
    _, n = store.ingest_document(db, src, extract_text(FARM.encode()), embedder, title="again", field="eligibility_text")
    assert n == 0 and db.scalar(select(func.count()).select_from(DocumentChunk)) == before
    other = HashingEmbedder(384)
    other.name = "hashing-v2-384-b"
    _, n2 = store.ingest_document(db, src, extract_text(FARM.encode()), other, title="again", field="eligibility_text")
    db.commit()
    assert n2 > 0 and db.scalar(select(DocumentChunk.embedding_model).where(DocumentChunk.scheme_id == s.id)) == "hashing-v2-384-b"
    assert store.retrieve(db, "tractor subsidy", embedder, k=3, scheme_code="FARM") == []        # stale model's vectors are not mixed


def test_verification_status_is_live_not_a_snapshot(db, corpus, embedder):
    (s, src) = corpus["PENSION"]
    assert store.retrieve(db, "annual family income", embedder, k=1)[0].verification_status == "candidate"
    src.verification_status = RS.VERIFIED
    db.commit()
    hit = store.retrieve(db, "annual family income", embedder, k=1)[0]
    assert hit.verification_status == "verified" and hit.verified


def test_filters_scheme_verified_only_and_min_score(db, corpus, embedder):
    (_, src) = corpus["FARM"]
    src.verification_status = RS.APPROVED
    db.commit()
    assert {h.scheme_code for h in store.retrieve(db, "income annual family agricultural land hectares", embedder, k=5)} == {"PENSION", "FARM"}
    assert {h.scheme_code for h in store.retrieve(db, "income annual family agricultural land hectares", embedder, k=5, verified_only=True)} == {"FARM"}
    assert {h.scheme_code for h in store.retrieve(db, "income annual family agricultural land hectares", embedder, k=5, scheme_code="PENSION")} == {"PENSION"}
    assert store.retrieve(db, "quantum chromodynamics", embedder, k=5, min_score=0.12) == []
    assert store.retrieve(db, "   ", embedder) == []


def test_pgvector_path_matches_python_fallback(db, corpus, embedder):
    if not store.pgvector_available(db):
        pytest.skip("pgvector is optional and is not installed in this PostgreSQL environment")

    assert db.scalar(text(
        "SELECT count(*) FROM document_chunks WHERE embedding_vec IS NOT NULL"
    )) == db.scalar(select(func.count()).select_from(DocumentChunk))

    for q, overlap, expected in (
        ("annual family income BPL card", 0.5, 1),
        ("family income BPL card agricultural land", 0.0, 2),
    ):
        db.info["pgvector"] = True
        via_vec = [
            (h.chunk_id, round(h.score, 4))
            for h in store.retrieve(db, q, embedder, k=5, min_overlap=overlap)
        ]

        db.info["pgvector"] = False
        via_py = [
            (h.chunk_id, round(h.score, 4))
            for h in store.retrieve(db, q, embedder, k=5, min_overlap=overlap)
        ]

        assert via_vec == via_py and len(via_vec) == expected, (q, via_vec, via_py)


def test_index_scheme_catalogue_indexes_each_field_separately(db, embedder, make_scheme, make_source):
    s = make_scheme(code="CAT", name="Catalogue Scheme")
    s.eligibility_text, s.benefits, s.details = "Must be a woman above 18.", "Rs 5000 per month.", None
    make_source(s)
    db.commit()
    out = store.index_schemes(db, embedder, scheme_codes=["CAT"])
    assert out["schemes_processed"] == 1 and out["chunks_created"] == 2
    assert {c.field for c in db.scalars(select(DocumentChunk))} == {"eligibility_text", "benefits"}
    assert store.index_schemes(db, embedder, scheme_codes=["CAT"])["chunks_created"] == 0     # idempotent
    s2 = make_scheme(code="NOSRC", name="No Source")
    s2.eligibility_text = "text"
    db.commit()
    assert store.index_scheme_catalogue(db, s2, embedder) == 0                                 # no source -> nothing to attribute to


# --- grounded answers ----------------------------------------------------------------------------------------------------------
def test_unsupported_question_gets_explicit_uncertainty_without_calling_the_llm(db, corpus, embedder):
    a = answer_question(db, "What is the capital of Australia?", embedder, ExplodingLLM())
    assert not a.answerable and a.answer == NO_EVIDENCE_TEXT and a.reason_code == "NO_EVIDENCE" and a.citations == [] and a.mode == "none"


def test_single_word_coincidence_is_not_evidence(db, corpus, embedder):
    # "income" matches the pension passage, but the other query words do not: one shared word is not enough
    a = answer_question(db, "income of the chief minister of australia", embedder, ExplodingLLM())
    assert not a.answerable and a.reason_code == "NO_EVIDENCE"
    assert store.retrieve(db, "income", embedder, k=3)                       # a one-word query may match on one word


def test_empty_index_is_distinguished_from_no_evidence(db, embedder):
    a = answer_question(db, "income limit?", embedder, None)
    assert not a.answerable and a.reason_code == "NO_DOCUMENTS" and a.answer == NO_DOCS_TEXT


def test_extractive_answer_when_no_llm_is_cited_and_labelled(db, corpus, embedder):
    a = answer_question(db, "what is the income limit for the pension", embedder, None)
    assert a.answerable and a.mode == "extractive" and not a.llm_used
    assert "no language model was used" in a.answer and "cannot judge whether they actually answer" in a.answer and "Rs 2,00,000" in a.answer and "[1]" in a.answer
    c = a.citations[0]
    assert c["scheme_code"] == "PENSION" and c["verification_status"] == "candidate" and c["source_url"]
    assert any("unverified catalogue text" in x for x in a.caveats) and any("does not change any approved rule" in x for x in a.caveats)


def test_llm_answer_accepted_only_when_grounded(db, corpus, embedder):
    good = FakeLLM({"answerable": True, "answer": "The family income must not exceed Rs 2,00,000.", "cited": [1]})
    a = answer_question(db, "income limit for pension?", embedder, good)
    assert a.mode == "llm" and a.llm_used and a.citations[0]["n"] == 1 and "2,00,000" in a.answer
    assert "Passages:" in good.calls[0]["user"] and "answerable=false" in good.calls[0]["system"]


@pytest.mark.parametrize("bad,why", [
    ({"answerable": True, "answer": "Income must not exceed Rs 5,00,000.", "cited": [1]}, "figures not present"),
    ({"answerable": True, "answer": "Income limit is 2,00,000.", "cited": []}, "cites no valid passage"),
    ({"answerable": True, "answer": "Income limit is 2,00,000.", "cited": [9]}, "cites no valid passage"),
    ({"answerable": "maybe"}, "ValidationError"),
    ({"answerable": True, "answer": "x" * 2000, "cited": [1]}, "ValidationError"),
])
def test_ungrounded_llm_answers_fall_back_to_extractive(db, corpus, embedder, bad, why):
    a = answer_question(db, "income limit for pension?", embedder, FakeLLM(bad))
    assert a.mode == "extractive" and a.answerable and any("rejected" in n and why in n for n in a.notes)
    assert "5,00,000" not in a.answer


def test_llm_declining_gives_uncertainty_and_failures_degrade_gracefully(db, corpus, embedder):
    a = answer_question(db, "income limit for pension?", embedder, FakeLLM({"answerable": False, "answer": "", "cited": []}))
    assert not a.answerable and a.reason_code == "LLM_DECLINED" and a.citations == []
    for exc, frag in ((UNAVAILABLE, "unavailable (CONNECTION)"), (LLMInvalidOutput("bad"), "rejected")):
        a = answer_question(db, "income limit for pension?", embedder, FakeLLM(exc))
        assert a.mode == "extractive" and a.answerable and any(frag in n for n in a.notes)


def test_verified_evidence_has_no_unverified_caveat_but_keeps_the_standing_one(db, corpus, embedder):
    corpus["PENSION"][1].verification_status = RS.VERIFIED
    db.commit()
    a = answer_question(db, "income limit for the pension", embedder, None, scheme_code="PENSION")
    assert not any("unverified" in c for c in a.caveats) and any("does not change" in c for c in a.caveats)


# --- retrieval must not activate or alter rules ----------------------------------------------------------------------------------
def test_indexing_and_answering_never_change_review_state_or_rules(db, corpus, embedder, demo):
    def snapshot():
        return ([(s.scheme_code, s.review_status.value) for s in db.scalars(select(Scheme).order_by(Scheme.scheme_code))],
                [(x.url, x.verification_status.value) for x in db.scalars(select(SchemeSource).order_by(SchemeSource.url))],
                db.scalar(select(func.count()).select_from(EligibilityRule)))
    before = snapshot()
    store.index_schemes(db, embedder)
    answer_question(db, "income limit for the pension", embedder, None)
    answer_question(db, "income support", embedder, None, scheme_code="SYN-INCOME-SUPPORT")
    db.commit()
    assert snapshot() == before


def test_rule_engine_cannot_reach_retrieval_and_rules_cannot_cite_chunks():
    root = pathlib.Path(__file__).resolve().parents[1] / "app"
    for module in list((root / "engine").glob("*.py")) + [root / "services" / "rule_loader.py", root / "services" / "dependency_service.py"]:
        tree = ast.parse(module.read_text())
        imported = {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        assert not any("retrieval" in m or "agents" in m for m in imported), f"{module.name} imports retrieval/agents"
    from app.models import RuleCondition
    assert {c.name for c in RuleCondition.__table__.columns} & {"chunk_id", "document_id"} == set()    # a rule can cite only a reviewed SchemeSource
    assert [fk.column.table.name for fk in RuleCondition.__table__.c.source_id.foreign_keys] == ["scheme_sources"]


def test_research_cohort_index_endpoint_indexes_catalogue_text_without_approving_sources(db, embedder, make_scheme, make_source):
    from app.api.rag_routes import index_selected_cohort

    selected = make_scheme(code="SELECTED", name="Selected scheme")
    selected.tags = ["research_cohort_50"]
    selected.details = "This catalogue record describes the scheme and its purpose."
    selected.documents_text = "Applicants may need an age certificate and bank account details."
    source = make_source(selected)
    db.commit()

    result = index_selected_cohort(db=db, embedder=embedder)
    db.refresh(source)
    assert result["schemes_selected"] == 1
    assert result["schemes_processed"] == 1
    assert result["chunks_created"] >= 2
    assert source.verification_status is RS.CANDIDATE  # indexing never verifies a source


def test_contradictory_mandatory_claim_falls_back_to_verbatim_timed_evidence(monkeypatch, embedder):
    from app.retrieval import answer as rag_answer
    from app.retrieval.store import Passage

    evidence = (
        "Hence, it is desirable (not mandatory) to provide Aadhaar Number for proper identification "
        "of the subscriber at the time of enrolment. However, Aadhaar details are to be submitted "
        "in due course of time, if not submitted at the time of enrolment."
    )
    passage = Passage(
        chunk_id="apy-chunk-23", score=0.8, content=evidence, scheme_code="MYS-apy", scheme_name="Atal Pension Yojana",
        source_id="source-apy", source_url="https://www.pfrda.org.in/w/faqs/atal-pension-yojana",
        source_type="central_official", verification_status="candidate", collected_at=None,
        document_title="Atal Pension Yojana — official source", field="official_source", page_start=None,
        page_end=None, char_start=0, char_end=len(evidence),
    )
    monkeypatch.setattr(rag_answer, "retrieve", lambda *args, **kwargs: [passage])

    # Force this test through the LLM validation path.
    # Otherwise targeted_response may return before the FakeLLM is called.
    monkeypatch.setattr(
        rag_answer,
        "targeted_response",
        lambda *args, **kwargs: None,
    )

    llm = FakeLLM({
        "answerable": True,
        "answer": (
            "Aadhaar is compulsory for joining APY. It is desirable but not mandatory to provide "
            "Aadhaar at enrolment. Aadhaar details can be submitted later."
        ),
        "cited": [1],
    })
    result = rag_answer.answer_question(
        db=None,
        question="Is Aadhaar compulsory at APY enrolment, or can it be submitted later?",
        embedder=embedder,
        llm=llm,
        scheme_code="MYS-apy",
    )

    assert result.mode == "extractive"
    assert "Aadhaar is compulsory" not in result.answer
    assert "not mandatory" in result.answer
    assert "due course of time" in result.answer
    assert len(result.citations) == 1
    assert "not mandatory" in result.citations[0]["snippet"]
    assert any("contradicts cited evidence" in note for note in result.notes)
