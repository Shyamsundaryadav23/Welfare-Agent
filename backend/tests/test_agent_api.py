import base64
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.api.deps import get_llm
from app.core.config import get_settings
from app.core.enums import Role
from tests.agent_helpers import BAD_JSON, FakeLLM, UNAVAILABLE, make_pdf
from tests.test_workflow import BASE, EFF_DATE, GOOD, STRUCT, TEXT


def iso(days=30):
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


@pytest.fixture
def setup(client, demo, make_user, make_stateful_citizen, auth):
    owner = make_user(Role.CITIZEN)
    citizen = make_stateful_citizen(BASE, user=owner, days_ago=400)
    return dict(owner=owner, citizen=citizen, h=auth(owner), cid=str(citizen.id))


def use_llm(client, *responses):
    llm = FakeLLM(*responses)
    client.app.dependency_overrides[get_llm] = lambda: llm
    return llm


def nl_body(setup, **kw):
    return {"citizen_id": setup["cid"], "text": TEXT, **kw}


def st_body(setup, **kw):
    return {"citizen_id": setup["cid"], "structured": STRUCT, "effective_at": iso(), **kw}


# --- security -----------------------------------------------------------------------------------------------------------------------
def test_all_agent_and_rag_endpoints_require_authentication(client, setup):
    rid = uuid.uuid4()
    for method, path, kw in [("post", "/api/agent/events", {"json": nl_body(setup)}), ("get", "/api/agent/status", {}),
                             ("get", f"/api/agent/runs/{rid}", {}), ("get", f"/api/agent/runs?citizen_id={setup['cid']}", {}),
                             ("post", f"/api/agent/runs/{rid}/confirm", {}), ("post", f"/api/agent/runs/{rid}/reject", {}),
                             ("post", f"/api/agent/runs/{rid}/clarify", {"json": {"text": "x"}}),
                             ("post", "/api/rag/ask", {"json": {"question": "income limit?"}}), ("get", "/api/rag/stats", {}),
                             ("post", "/api/rag/index", {"json": {}}), ("post", f"/api/rag/sources/{rid}/documents", {"json": {"title": "t", "text": "x"}})]:
        assert getattr(client, method)(path, **kw).status_code == 401, path


def test_other_citizens_cannot_use_my_runs(client, setup, make_user, auth):
    use_llm(client, GOOD)
    run = client.post("/api/agent/events", json=nl_body(setup), headers=setup["h"]).json()
    other = auth(make_user(Role.CITIZEN))
    assert client.post("/api/agent/events", json=nl_body(setup), headers=other).status_code == 404
    for method, path, kw in [("get", f"/api/agent/runs/{run['run_id']}", {}), ("post", f"/api/agent/runs/{run['run_id']}/confirm", {}),
                             ("post", f"/api/agent/runs/{run['run_id']}/reject", {}), ("get", f"/api/agent/runs?citizen_id={setup['cid']}", {}),
                             ("post", f"/api/agent/runs/{run['run_id']}/clarify", {"json": {"text": "more"}})]:
        assert getattr(client, method)(path, headers=other, **kw).status_code == 404, path
    assert client.get(f"/api/citizens/{setup['cid']}/states", headers=setup["h"]).json()[-1]["version"] == 1


def test_researcher_acts_only_on_synthetic_citizens(client, setup, make_user, make_stateful_citizen, auth):
    r = auth(make_user(Role.RESEARCHER))
    assert client.post("/api/agent/events", json=st_body(setup), headers=r).status_code == 201
    real = make_stateful_citizen(BASE, synthetic=False)
    assert client.post("/api/agent/events", json={**st_body(setup), "citizen_id": str(real.id)}, headers=r).status_code == 404


@pytest.mark.parametrize("patch", [
    {"text": None}, {"structured": STRUCT}, {"text": "   "}, {"text": "x" * 2001}, {"confirm": True},
    {"text": None, "structured": {"changes": {}}}, {"text": None, "structured": {"changes": {"a": {"new": 1}}, "note": "n" * 2000}},
    {"citizen_id": "nope"},
])
def test_malformed_requests_are_422(client, setup, patch):
    body = {**nl_body(setup), **patch}
    if "text" in patch and patch["text"] is None and "structured" not in patch:
        body.pop("text")
    assert client.post("/api/agent/events", json=body, headers=setup["h"]).status_code == 422


# --- the two input paths -------------------------------------------------------------------------------------------------------------
def test_structured_submission_works_with_no_model_configured(client, setup):
    r = client.post("/api/agent/events", json=st_body(setup, confirm=True), headers=setup["h"])
    assert r.status_code == 201
    v = r.json()
    assert v["status"] == "succeeded" and v["llm"]["used"] is False and v["mode"] == "structured"
    assert v["result"]["states"] == {"previous_version": 1, "current_version": 2}
    assert {t["scheme_code"]: t["transition_type"] for t in v["result"]["transitions"]}["SYN-INCOME-SUPPORT"] == "NEWLY_ELIGIBLE"
    assert client.get(f"/api/citizens/{setup['cid']}/states", headers=setup["h"]).json()[-1]["version"] == 2


def test_natural_language_without_a_model_degrades_to_the_structured_fallback(client, setup):
    v = client.post("/api/agent/events", json=nl_body(setup), headers=setup["h"]).json()
    assert v["status"] == "interpretation_unavailable" and "structured" in v["fallback"] and v["errors"][0]["reason"] == "DISABLED"
    assert client.get(f"/api/citizens/{setup['cid']}/states", headers=setup["h"]).json()[-1]["version"] == 1
    ok = client.post("/api/agent/events", json=st_body(setup, confirm=True), headers=setup["h"]).json()           # app still fully usable
    assert ok["status"] == "succeeded"


def test_natural_language_flow_over_http(client, setup):
    llm = use_llm(client, GOOD)
    r = client.post("/api/agent/events", json=nl_body(setup), headers=setup["h"])
    assert r.status_code == 201
    v = r.json()
    assert v["status"] == "awaiting_confirmation" and v["confirmation_required"] and v["llm"]["used"] and "result" not in v
    assert client.get(f"/api/citizens/{setup['cid']}/states", headers=setup["h"]).json()[-1]["version"] == 1          # nothing committed
    done = client.post(f"/api/agent/runs/{v['run_id']}/confirm", headers=setup["h"]).json()
    assert done["status"] == "succeeded" and done["confirmation"]["via"] == "explicit confirmation" and len(llm.calls) == 1
    assert {t["scheme_code"]: t["transition_type"] for t in done["result"]["transitions"]}["SYN-LIVELIHOOD-GRANT"] == "NEWLY_ELIGIBLE"
    trace = client.get(f"/api/agent/runs/{v['run_id']}", headers=setup["h"]).json()
    assert trace["trace"]["execution_id"] == v["run_id"] and [s["step"] for s in trace["trace"]["steps"]][-1] == "persist_trace"
    assert trace["trace"]["states"] == {"previous_version": 1, "current_version": 2} and trace["trace"]["evidence_refs"]
    assert [x["run_id"] for x in client.get(f"/api/agent/runs?citizen_id={setup['cid']}", headers=setup["h"]).json()] == [v["run_id"]]
    # transitions created by the workflow are visible through the Stage 2 endpoint too, with explanations
    tr = client.get(f"/api/citizens/{setup['cid']}/transitions?transition_type=NEWLY_ELIGIBLE", headers=setup["h"]).json()
    assert {t["scheme_code"] for t in tr} == {"SYN-INCOME-SUPPORT", "SYN-LIVELIHOOD-GRANT"} and all(t["explanation"] for t in tr)


def test_missing_effective_date_defaults_to_report_time_over_http(client, setup):
    use_llm(client, GOOD)
    text = "I lost my job and my annual family income decreased from ₹3.5 lakh to ₹2 lakh."
    v = client.post("/api/agent/events", json=nl_body(setup, text=text), headers=setup["h"]).json()
    assert v["status"] == "awaiting_confirmation" and v["clarifications"] == []
    assert v["proposal"]["effective_at"]
    assert v["confirmation_required"] is True
    assert client.post(f"/api/agent/runs/{v['run_id']}/clarify", json={"text": "again"}, headers=setup["h"]).status_code == 409


def test_model_failures_over_http(client, setup):
    use_llm(client, UNAVAILABLE)
    assert client.post("/api/agent/events", json=nl_body(setup), headers=setup["h"]).json()["status"] == "interpretation_unavailable"
    use_llm(client, {"changes": "garbage"})
    v = client.post("/api/agent/events", json=nl_body(setup), headers=setup["h"]).json()
    assert v["status"] == "awaiting_clarification" and v["clarifications"][0]["code"] == "INTERPRETATION_FAILED"


def test_invalid_structured_event_is_reported_with_issue_codes(client, setup):
    v = client.post("/api/agent/events", json={**st_body(setup), "structured": {"changes": {"age": {"new": 20}}}}, headers=setup["h"]).json()
    assert v["status"] == "invalid" and v["validation"]["issues"][0]["code"] == "INVALID_TRANSITION"


def test_confirm_reject_state_machine_over_http(client, setup):
    use_llm(client, GOOD)
    a = client.post("/api/agent/events", json=nl_body(setup), headers=setup["h"]).json()["run_id"]
    assert client.post(f"/api/agent/runs/{a}/confirm", headers=setup["h"]).status_code == 200
    r = client.post(f"/api/agent/runs/{a}/confirm", headers=setup["h"])
    assert r.status_code == 409 and r.json()["detail"]["code"] == "RUN_NOT_AWAITING_CONFIRMATION"
    use_llm(client, {"changes": [{"attribute": "annual_household_income", "old_value": None, "new_value": 200000,
                                  "evidence": "income decreased from ₹3.5 lakh to ₹2 lakh"}], "ambiguities": []})
    b = client.post("/api/agent/events", json=nl_body(setup, text=f"My annual family income decreased from ₹3.5 lakh to ₹2 lakh on {EFF_DATE}."),
                    headers=setup["h"])
    # (income is already 2 lakh after the first run, so this is a no-op and is refused as invalid)
    assert b.json()["status"] == "invalid"
    assert client.post(f"/api/agent/runs/{uuid.uuid4()}/confirm", headers=setup["h"]).status_code == 404
    assert client.get("/api/agent/runs/not-a-uuid", headers=setup["h"]).status_code == 422


def test_reject_over_http(client, setup):
    use_llm(client, GOOD)
    run = client.post("/api/agent/events", json=nl_body(setup), headers=setup["h"]).json()["run_id"]
    assert client.post(f"/api/agent/runs/{run}/reject", headers=setup["h"]).json()["status"] == "rejected"
    assert client.post(f"/api/agent/runs/{run}/confirm", headers=setup["h"]).status_code == 409
    assert client.get(f"/api/citizens/{setup['cid']}/states", headers=setup["h"]).json()[-1]["version"] == 1


def test_status_endpoint_reports_availability_without_secrets(client, setup, monkeypatch):
    s = client.get("/api/agent/status", headers=setup["h"]).json()
    assert s["natural_language"]["enabled"] is False and s["natural_language"]["usable"] is False and s["structured_submission"]["available"]
    assert s["embedding"]["available"]
    assert s["embedding"]["lexical"] is True

    # pgvector is optional; lexical retrieval remains supported without it.
    assert isinstance(s["pgvector"], bool)
    monkeypatch.setenv("OLLAMA_ENABLED", "true")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:9")                      # nothing listens here
    get_settings.cache_clear()
    try:
        s = client.get("/api/agent/status", headers=setup["h"]).json()
        assert s["natural_language"]["enabled"] and not s["natural_language"]["usable"] and "Cannot connect" in s["natural_language"]["detail"]
        assert "127.0.0.1" not in str(s) and "secret" not in str(s).lower()
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


# --- RAG endpoints --------------------------------------------------------------------------------------------------------------------
def index_all(client, make_user, auth):
    admin = auth(make_user(Role.ADMIN))
    r = client.post("/api/rag/index", json={}, headers=admin)
    assert r.status_code == 200
    return admin, r.json()


def test_ask_before_indexing_says_there_are_no_documents(client, setup):
    a = client.post("/api/rag/ask", json={"question": "What is the income limit?"}, headers=setup["h"]).json()
    assert a["answerable"] is False and a["reason_code"] == "NO_DOCUMENTS" and a["citations"] == []


def test_index_then_ask_returns_cited_evidence_with_caveats(client, setup, make_user, auth):
    admin, out = index_all(client, make_user, auth)
    assert out["chunks_created"] > 0 and "does not verify" in out["note"]
    a = client.post("/api/rag/ask", json={"question": "Who is eligible for the demo income support", "scheme_code": "SYN-INCOME-SUPPORT"}, headers=setup["h"]).json()
    assert a["answerable"] and a["mode"] == "extractive" and a["citations"][0]["scheme_code"] == "SYN-INCOME-SUPPORT"
    c = a["citations"][0]
    assert c["source_url"].startswith("synthetic://") and c["verification_status"] == "approved"
    assert c["field"] in {"eligibility_text", "benefits", "details"} and c["source_id"] and c["document_title"]
    assert client.post("/api/rag/ask", json={"question": "capital of australia"}, headers=setup["h"]).json()["reason_code"] == "NO_EVIDENCE"
    assert client.post("/api/rag/ask", json={"question": "x"}, headers=setup["h"]).status_code == 422
    assert client.post("/api/rag/ask", json={"question": "valid question", "scheme_code": "NOPE"}, headers=setup["h"]).status_code == 404


def test_ask_with_a_model_uses_only_grounded_answers(client, setup, make_user, auth):
    index_all(client, make_user, auth)
    use_llm(client, {"answerable": True, "answer": "The scheme text is fictional.", "cited": [1]})
    a = client.post("/api/rag/ask", json={"question": "Who is eligible for the demo income support", "scheme_code": "SYN-INCOME-SUPPORT"}, headers=setup["h"]).json()
    assert a["mode"] == "llm" and a["llm_used"] and a["citations"][0]["n"] == 1
    use_llm(client, {"answerable": True, "answer": "The limit is 99,999.", "cited": [1]})
    a = client.post("/api/rag/ask", json={"question": "Who is eligible for the demo income support", "scheme_code": "SYN-INCOME-SUPPORT"}, headers=setup["h"]).json()
    assert a["mode"] == "extractive" and any("rejected" in n for n in a["notes"])


def test_verified_only_filter(client, setup, make_user, auth, make_scheme, make_source, db):
    admin, _ = index_all(client, make_user, auth)
    q = {"question": "demo scheme fictional", "verified_only": True}
    a = client.post("/api/rag/ask", json=q, headers=setup["h"]).json()
    assert a["answerable"] and all(c["verification_status"] in ("verified", "approved") for c in a["citations"])


def test_index_and_upload_permissions_and_validation(client, setup, make_user, auth, db, make_scheme, make_source):
    s = make_scheme(code="UP-1", name="Upload Scheme")
    src = make_source(s)
    citizen_h, researcher, admin = setup["h"], auth(make_user(Role.RESEARCHER)), auth(make_user(Role.ADMIN))
    assert client.post("/api/rag/index", json={}, headers=citizen_h).status_code == 403
    assert client.post("/api/rag/index", json={"limit": 0}, headers=admin).status_code == 422
    assert client.post("/api/rag/index", json={"scheme_codes": ["UP-1"]}, headers=researcher).status_code == 200
    url = f"/api/rag/sources/{src.id}/documents"
    body = {"title": "Guidelines", "text": "Applicants must hold a residence certificate."}
    assert client.post(url, json=body, headers=researcher).status_code == 403                  # only admins add documents
    assert client.post(url, json=body, headers=citizen_h).status_code == 403
    r = client.post(url, json=body, headers=admin)
    assert r.status_code == 201 and r.json()["chunks_created"] == 1 and r.json()["source_verification_status"] == "candidate"
    assert client.post(url, json=body, headers=admin).json()["chunks_created"] == 0            # idempotent
    for bad, code in [({"title": "t"}, 422), ({"title": "t", "text": "a", "content_base64": "YQ=="}, 422),
                      ({"title": "t", "content_base64": "!!not base64!!"}, 422), ({"title": "t", "text": "   "}, 422),
                      ({"title": "t", "content_base64": base64.b64encode(b"\x00\x01").decode(), "media_type": "image/png"}, 422),
                      ({"title": "", "text": "x"}, 422)]:
        assert client.post(url, json=bad, headers=admin).status_code == code, bad
    assert client.post(f"/api/rag/sources/{uuid.uuid4()}/documents", json=body, headers=admin).status_code == 404
    assert client.post("/api/rag/sources/not-a-uuid/documents", json=body, headers=admin).status_code == 404


def test_pdf_upload_keeps_page_numbers_for_citations(client, setup, make_user, auth, make_scheme, make_source):
    s = make_scheme(code="PDF-1", name="Pdf Scheme")
    src = make_source(s)
    admin = auth(make_user(Role.ADMIN))
    pdf = base64.b64encode(make_pdf(["Cover page with introduction.", "Section two: beneficiaries must hold a residence certificate."])).decode()
    r = client.post(f"/api/rag/sources/{src.id}/documents", headers=admin, json={
        "title": "Guidelines.pdf", "media_type": "application/pdf", "content_base64": pdf, "collected_at": "2025-03-04T00:00:00+05:30"})
    assert r.status_code == 201 and r.json()["pages"] == 2 and r.json()["extraction_method"] == "pypdf"
    a = client.post("/api/rag/ask", json={"question": "residence certificate beneficiaries", "scheme_code": "PDF-1"}, headers=setup["h"]).json()
    c = a["citations"][0]
    assert c["page_start"] == 2 and c["document_title"] == "Guidelines.pdf" and c["collected_at"].startswith("2025-03-03")      # stored as UTC
    assert client.get("/api/rag/stats", headers=setup["h"]).json()["chunks_by_source_verification_status"] == {"candidate": 2}


# --- acceptance: retrieval must not silently activate an unverified rule ---------------------------------------------------------------------
def test_retrieved_text_never_becomes_an_active_rule(client, setup, make_user, auth, make_scheme, make_source, db):
    from sqlalchemy import func, select
    from app.models import EligibilityRule, Scheme
    s = make_scheme(code="CAND-RULE", name="Candidate Scheme")
    src = make_source(s)
    admin = auth(make_user(Role.ADMIN))
    client.post(f"/api/rag/sources/{src.id}/documents", headers=admin, json={
        "title": "Leaflet", "text": "Eligibility: annual household income must not exceed Rs 1. Applicants must be at least 18 years old."})
    a = client.post("/api/rag/ask", json={"question": "annual household income eligibility", "scheme_code": "CAND-RULE"}, headers=setup["h"]).json()
    assert a["answerable"] and any("unverified" in c for c in a["caveats"]) and a["citations"][0]["verification_status"] == "candidate"
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(EligibilityRule).join(Scheme).where(Scheme.scheme_code == "CAND-RULE")) == 0
    assert db.scalar(select(Scheme.review_status).where(Scheme.scheme_code == "CAND-RULE")).value == "candidate"
    ev = client.post("/api/eligibility/evaluate", json={"citizen_id": setup["cid"], "scheme_codes": ["CAND-RULE"]}, headers=setup["h"]).json()["results"][0]
    assert ev["status"] == "UNKNOWN" and ev["rule_id"] is None and ev["reason_codes"] == [{"code": "NO_RULE"}]
    # an event that touches 'income' does not pull the scheme in either: selection uses approved dependency records only
    v = client.post("/api/agent/events", json=st_body(setup, confirm=True), headers=setup["h"]).json()
    assert "CAND-RULE" not in {e["scheme_code"] for e in v["result"]["evaluations"]}
