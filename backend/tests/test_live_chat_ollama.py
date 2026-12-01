"""OPTIONAL: runs only when a real Ollama server is reachable AND the configured model is downloaded.
    OLLAMA_LIVE_TEST=1 LLM_PROVIDER=ollama LLM_MODEL=qwen3:1.7b OLLAMA_URL=http://localhost:11434 pytest tests/test_live_chat_ollama.py -s
It asserts STRUCTURAL invariants only (valid status, grounded citations, engine statuses untouched); answer QUALITY is judged by
the evaluation set (scripts/run_llm_eval.py + evaluation/llm_chat_eval), not by pass/fail here."""
import os

import pytest

from app.agents.llm import check_llm_health
from app.core.config import Settings, get_settings
from app.core.enums import ReviewStatus as RS, Role
from app.core.ratelimit import chat_limiter
from app.retrieval import store
from app.retrieval.extract import extract_text
from tests.test_workflow import BASE

pytestmark = pytest.mark.skipif(os.environ.get("OLLAMA_LIVE_TEST") != "1", reason="set OLLAMA_LIVE_TEST=1 to run against a real Ollama")


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", os.environ.get("LLM_PROVIDER", "ollama"))
    monkeypatch.setenv("DEMO_MODE", "true")
    monkeypatch.setenv("CHAT_RATE_LIMIT_PER_MINUTE", "1000")
    get_settings.cache_clear()
    health = check_llm_health(get_settings(), timeout=5)
    if not health.usable:
        pytest.skip(f"Ollama/model not usable: {health.detail}")
    chat_limiter.reset()
    yield health
    get_settings.cache_clear()


def test_real_model_answers_in_english_and_hindi_with_valid_citations(client, live, demo, db, embedder, make_user, make_stateful_citizen, make_scheme, make_source, auth):
    u = make_user(Role.CITIZEN)
    make_stateful_citizen(BASE, user=u, days_ago=400)
    s = make_scheme(code="PENSION", name="Old Age Pension")
    src = make_source(s, status=RS.VERIFIED, url="https://example.org/pension")
    store.ingest_document(db, src, extract_text(b"Applicants must submit an Aadhaar card, a BPL card and a bank passbook.", "text/plain"), embedder, title="t", field="documents_text")
    db.commit()
    h = auth(u)
    for q, lang in [("What documents are required for Old Age Pension?", "en"), ("Old Age Pension के लिए कौन-कौन से दस्तावेज चाहिए?", "hi")]:
        r = client.post("/api/chat/messages", headers=h, json={"message": q}).json()
        print(f"\n[{lang}] status={r['status']} latency_ms={r['llm']['latency_ms']} tokens={r['llm']['prompt_tokens']}/{r['llm']['completion_tokens']}\n{r['text']}")
        assert r["language"] == lang and r["status"] in {"answered", "invalid_model_response", "no_evidence"}
        assert all(c["source_url"] == "https://example.org/pension" for c in r["citations"])
    e = client.post("/api/chat/messages", headers=h, json={"message": "Am I eligible for Demo Income Support?"}).json()
    print("\n[eligibility]", e["status"], e["degraded"], "\n", e["text"])
    assert e["status"] == "eligibility"
    assert next(x for x in e["eligibility"]["results"] if x["scheme_code"] == "SYN-INCOME-SUPPORT")["status"] == "NOT_ELIGIBLE"
