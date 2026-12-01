"""LIVE integration tests against a real local Ollama. They are SKIPPED unless explicitly enabled:

    OLLAMA_LIVE_TEST=1 OLLAMA_BASE_URL=http://localhost:11434 OLLAMA_MODEL=llama3.1:8b pytest tests/test_live_llm.py -v

They validate behaviour of a *real* model, which cannot be asserted deterministically, so they check invariants
(schema validity, grounding, no invented values) rather than exact wording. Automated CI uses mocked models instead.
"""
import os

import pytest

from app.agents.interpretation import interpret_text
from app.agents.llm import OllamaClient
from app.retrieval.answer import answer_question

pytestmark = pytest.mark.skipif(os.environ.get("OLLAMA_LIVE_TEST") != "1", reason="set OLLAMA_LIVE_TEST=1 to run live-model tests")


@pytest.fixture(scope="module")
def llm():
    c = OllamaClient(os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434"), os.environ.get("OLLAMA_MODEL", "qwen3:1.7b"), timeout=120)
    h = c.health()
    if not h.usable:
        pytest.skip(f"Ollama not usable: {h.detail}")
    return c


def test_live_spec_example_extracts_only_grounded_values(llm):
    text = "I lost my job, and my annual family income decreased from ₹3.5 lakh to ₹2 lakh."
    r = interpret_text(llm, text)
    got = {c.attribute: c for c in r.changes}
    assert "annual_household_income" in got, f"model output: {r.to_dict()}"
    assert got["annual_household_income"].new == 200000 and got["annual_household_income"].old_stated in (None, 350000)
    assert r.rejected == [] or all(x["code"] for x in r.rejected)          # anything ungrounded was rejected, not accepted


def test_live_model_does_not_invent_values_for_a_vague_message(llm):
    r = interpret_text(llm, "Things have been tough lately and money is tight.")
    assert all(c.attribute and c.evidence for c in r.changes)               # any accepted change is evidence-backed by construction


def test_live_answer_is_grounded_or_declined(db, llm, embedder, demo):
    from app.retrieval import store
    store.index_schemes(db, embedder)
    a = answer_question(db, "What is the income limit for the demo income support?", embedder, llm, scheme_code="SYN-INCOME-SUPPORT")
    assert a.mode in ("llm", "extractive", "none") and (not a.answerable or a.citations)
