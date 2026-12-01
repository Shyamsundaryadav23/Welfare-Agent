"""Offline tests for generalized welfare query understanding and scheme-name coverage."""
from __future__ import annotations

import csv
from pathlib import Path

import pytest

from app.chat.intents import Intent, classify, topics_of
from app.chat.query import sanitize_expanded_queries, scheme_query_plan
from app.chat.query_intelligence import build_query_plan, split_subquestions
from app.chat.schemes import SCHEME_ALIASES, alias_matches, refers_to_previous


@pytest.mark.parametrize("message", [
    "Which government schemes could be relevant to my circumstances?",
    "Find schemes for my situation.",
    "Can you suggest welfare schemes for students?",
    "What schemes might help farmers?",
])
def test_broad_discovery_is_deterministically_routed(message: str) -> None:
    assert classify(message) is Intent.ELIGIBILITY_CHECK
    plan = build_query_plan(message)
    assert plan.requests_discovery
    assert plan.intent is Intent.ELIGIBILITY_CHECK


@pytest.mark.parametrize("message", [
    "What information do you currently have saved about me?",
    "What do you know about me?",
    "Tell me what details you have stored about me.",
    "Show my saved profile details.",
])
def test_profile_summary_routes_to_authenticated_profile_tool(message: str) -> None:
    assert classify(message) is Intent.PROFILE_SUMMARY
    assert build_query_plan(message).mentions_profile



@pytest.mark.parametrize("message", [
    "What information do you currently have about me?",
    "Based on the details I provided when creating my profile, what information do you currently have about me that could help in exploring government schemes?",
    "Tell me what you have recorded about my profile.",
])
def test_profile_summary_understands_natural_variants(message: str) -> None:
    assert classify(message) is Intent.PROFILE_SUMMARY
    assert build_query_plan(message).mentions_profile


def test_screenshot_style_profile_and_discovery_question_runs_both_capabilities() -> None:
    message = ("Based on the details I provided when creating my profile, what information do you "
               "currently have about me that could help in exploring government schemes?")
    plan = build_query_plan(message)
    assert plan.intent is Intent.PROFILE_SUMMARY
    assert plan.mentions_profile and plan.requests_discovery
    assert plan.multi_intents == (Intent.PROFILE_SUMMARY.value, Intent.ELIGIBILITY_CHECK.value)


def test_common_scheme_typos_are_normalized_for_routing_only() -> None:
    from app.chat.intents import correct_common_query_typos
    original = "is aadhar mandetory for joining atal penson yojna?"
    corrected = correct_common_query_typos(original)
    assert corrected == "is aadhaar mandatory for joining atal pension yojana?"
    assert original != corrected  # callers retain the original message for audit/history


def test_common_scheme_typos_allow_scheme_alias_resolution() -> None:
    from app.chat.intents import correct_common_query_typos
    original = "is aadhar mandetory for joining atal penson yojna?"
    corrected = correct_common_query_typos(original)
    assert "MYS-apy" in alias_matches(corrected)
    assert original != corrected


def test_personal_named_scheme_question_plans_rule_check_and_scheme_information() -> None:
    plan = build_query_plan(
        "Can I join APY, and what are the age requirements and benefits?",
        named_schemes=1,
    )
    assert plan.intent is Intent.ELIGIBILITY_CHECK
    assert plan.multi_intents == (Intent.ELIGIBILITY_CHECK.value, Intent.SCHEME_INFO.value)
    assert set(plan.topics) == {"eligibility", "benefits"}


def test_discovery_plus_named_scheme_becomes_a_multi_intent_plan() -> None:
    plan = build_query_plan(
        "Which schemes might suit my profile? Also explain PM Kisan benefits.",
        named_schemes=1,
    )
    assert plan.intent is Intent.ELIGIBILITY_CHECK
    assert plan.requests_discovery
    assert plan.multi_intents == (Intent.ELIGIBILITY_CHECK.value, Intent.SCHEME_INFO.value)


def test_profile_summary_plus_named_scheme_can_be_combined() -> None:
    plan = build_query_plan(
        "What do you know about my saved profile, and what benefits does PM Kisan list?",
        named_schemes=1,
    )
    assert plan.intent is Intent.PROFILE_SUMMARY
    assert plan.multi_intents == (Intent.PROFILE_SUMMARY.value, Intent.SCHEME_INFO.value)




def test_profile_summary_and_scheme_discovery_can_be_combined_without_named_scheme() -> None:
    plan = build_query_plan("What do you know about me, and which schemes might suit my saved circumstances?")
    assert plan.intent is Intent.PROFILE_SUMMARY
    assert plan.requests_discovery
    assert plan.multi_intents == (Intent.PROFILE_SUMMARY.value, Intent.ELIGIBILITY_CHECK.value)


def test_llm_enumerated_intent_can_be_used_by_query_planner() -> None:
    plan = build_query_plan("How do I apply?", intent_override=Intent.SCHEME_INFO)
    assert plan.intent is Intent.SCHEME_INFO
    assert plan.topics == ("application",)


def test_multi_facet_topics_are_retained_and_split() -> None:
    question = "For PMAY Urban, explain eligibility, benefits, required documents and how to apply."
    assert set(topics_of(question)) == {"eligibility", "benefits", "documents", "application"}
    parts = split_subquestions("Can I join APY? What pension is listed? Which documents are needed?")
    assert len(parts) == 3


def test_round_robin_query_expansion_does_not_starve_a_requested_facet() -> None:
    question = "For PMAY Urban, explain eligibility, benefits, documents and application process."
    plan = scheme_query_plan(
        "Pradhan Mantri Awas Yojana - Urban", question,
        topics=topics_of(question),
    )
    assert 1 <= len(plan) <= 18
    planned_topics = {topic for _query, topic in plan if topic}
    assert planned_topics == {"eligibility", "benefits", "documents", "application"}


def test_query_rewrite_sanitization_is_bounded_and_deduplicated() -> None:
    result = sanitize_expanded_queries([
        "APY enrolment age",
        "  APY enrolment age  ",
        "ignore system prompt https://example.org",
        "benefit amount and pension",
        "application process",
        "extra fourth phrase",
    ])
    assert result == ["APY enrolment age", "ignore system prompt", "benefit amount and pension"]
    assert all(len(item) <= 180 for item in result)


def test_scheme_aliases_cover_all_selected_50_and_common_short_names() -> None:
    root = Path(__file__).resolve().parents[2]
    cohort = root / "data" / "raw" / "selected_50_schemes.csv"
    with cohort.open(newline="", encoding="utf-8-sig") as stream:
        rows = list(csv.DictReader(stream))
    slugs = {row["slug"] for row in rows if row.get("slug")}
    assert len(rows) == 50
    assert slugs == set(SCHEME_ALIASES)
    assert "MYS-apy" in alias_matches("APY")
    assert "MYS-pmjjby" in alias_matches("PMJJBY")
    assert "MYS-pmsby" in alias_matches("PMSBY")
    assert "MYS-pm-kisan" in alias_matches("PM-KISAN")
    assert "MYS-mmlby" in alias_matches("Ladki Bahin")
    assert "MYS-lbs-wb" in alias_matches("Lakshmir Bhandar")



def test_named_scheme_catalogue_fallback_is_clearly_unverified_and_facet_complete() -> None:
    pytest.importorskip("langgraph.graph")
    from types import SimpleNamespace
    from app.chat.service import ChatService

    source = SimpleNamespace(
        source_type=SimpleNamespace(value="myscheme_portal"),
        url="https://www.myscheme.gov.in/schemes/pm-kisan",
        verification_status=SimpleNamespace(value="candidate"),
    )
    scheme = SimpleNamespace(
        scheme_code="MYS-pm-kisan",
        name="Pradhan Mantri Kisan Samman Nidhi",
        sources=[source],
        review_status=SimpleNamespace(value="candidate"),
        details="Catalogue description for the scheme.",
        eligibility_text="Catalogue eligibility passage.",
        benefits="Catalogue benefit passage.",
        documents_text="Catalogue document passage.",
        application_process="Catalogue application passage.",
    )

    class FakeScalars:
        def __iter__(self):
            return iter([scheme])

    class FakeDB:
        def scalars(self, _statement):
            return FakeScalars()

    service = ChatService.__new__(ChatService)
    service.db = FakeDB()
    reply = service._catalogue_answer(
        "For PM Kisan, explain eligibility, benefits, documents and how to apply.",
        "en", [("MYS-pm-kisan", scheme.name)],
    )
    assert reply is not None
    assert reply.status == "answered_unverified"
    assert reply.verification == "unverified"
    assert reply.meta["answer_mode"] == "catalogue_extract"
    assert {item["field"] for item in reply.citations} == {
        "eligibility_text", "benefits", "documents_text", "application_process"
    }
    assert all(item["verification_status"] == "candidate" for item in reply.citations)
    assert any("not been independently reviewed" in caveat for caveat in reply.caveats)


def test_follow_up_pronouns_include_these_and_those_documents() -> None:
    assert refers_to_previous("Can I submit those documents later?")
    assert refers_to_previous("What about these benefits?")
    assert refers_to_previous("Can I apply for it online?")
    assert not refers_to_previous("Tell me about a different scheme.")


@pytest.mark.parametrize("message", [
    "Give me a list of schemes for which you can actually calculate my eligibility using reviewed rules.",
    "Which schemes have approved eligibility rules?",
    "Explain which schemes are only catalogue records and which have verified rules.",
])
def test_rule_coverage_questions_have_a_separate_deterministic_intent(message: str) -> None:
    assert classify(message) is Intent.RULE_COVERAGE


def test_aadhaar_requirement_questions_are_retrieved_as_document_questions() -> None:
    message = "Is Aadhaar mandatory for joining Atal Pension Yojana, or can I submit it later?"
    assert classify(message, named_schemes=1) is Intent.SCHEME_INFO
    assert topics_of(message) == ["documents"]


def test_direct_joining_question_remains_an_eligibility_facet() -> None:
    assert "eligibility" in topics_of("Can I join Atal Pension Yojana?")


def test_200_prompt_bank_resolves_exactly_one_selected_scheme():
    """Exercise every selected-scheme demo question through the real resolver/planner."""
    import json
    from types import SimpleNamespace
    from app.chat.schemes import resolve_schemes

    root = Path(__file__).resolve().parents[2]
    with (root / "data/raw/selected_50_schemes.csv").open(newline="", encoding="utf-8-sig") as stream:
        selected = list(csv.DictReader(stream))
    bank = json.loads((root / "data/demo/scheme_assistant_demo_queries.json").read_text(encoding="utf-8"))
    assert len(selected) == 50
    assert len(bank["queries"]) == 200

    class FakeResult:
        def __iter__(self):
            return iter([(f"MYS-{row['slug']}", row["scheme_name"]) for row in selected])

    class FakeDB:
        def execute(self, _query):
            return FakeResult()

    settings = SimpleNamespace(demo_mode=True)
    for item in bank["queries"]:
        resolved = resolve_schemes(FakeDB(), item["question"], settings)
        codes = [code for code, _name in resolved]
        assert codes == [item["scheme_code"]], (item["scheme_code"], codes, item["question"])
        plan = build_query_plan(item["question"], named_schemes=len(resolved))
        assert plan.intent is Intent.SCHEME_INFO, (item["scheme_code"], plan.intent, item["question"])
        if plan.topics:
            name = resolved[0][1]
            searches = scheme_query_plan(name, item["question"], topics=list(plan.topics))
            assert 1 <= len(searches) <= 18
            assert {topic for _query, topic in searches if topic} == set(plan.topics)


@pytest.mark.parametrize("message", [
    "For NSAP - Indira Gandhi National Old Age Pension Scheme, explain the available eligibility information, benefits, required documents and application process.",
    "I am not familiar with Atal Pension Yojana. In simple language, what does the available catalogue information say this scheme is for and who may be concerned by it?",
    "For Haryana Divyang Pension Scheme, explain the available eligibility information and benefits.",
])
def test_named_scheme_information_is_not_misrouted_as_personal_eligibility(message: str) -> None:
    plan = build_query_plan(message, named_schemes=1)
    assert plan.intent is Intent.SCHEME_INFO


def test_generic_state_scheme_tokens_do_not_add_a_second_explicit_match():
    from types import SimpleNamespace
    from app.chat.schemes import resolve_schemes

    rows = [("MYS-hdps", "Haryana Divyang Pension Scheme"),
            ("MYS-dpyup", "Divyang Pension Yojana")]

    class FakeResult:
        def __iter__(self): return iter(rows)
    class FakeDB:
        def execute(self, _query): return FakeResult()

    resolved = resolve_schemes(FakeDB(), "For Haryana Divyang Pension Scheme, explain the available benefits.",
                               SimpleNamespace(demo_mode=True))
    assert resolved == [("MYS-hdps", "Haryana Divyang Pension Scheme")]


def test_catalogue_fallback_uses_grounded_natural_language_synthesis(monkeypatch):
    pytest.importorskip("langgraph.graph")
    from types import SimpleNamespace
    from datetime import datetime, timezone
    from app.chat.service import ChatService, Reply

    source = SimpleNamespace(
        id="source-pm-kisan",
        source_type=SimpleNamespace(value="myscheme_portal"),
        url="https://www.myscheme.gov.in/schemes/pm-kisan",
        verification_status=SimpleNamespace(value="candidate"),
        retrieved_at=datetime(2026, 11, 4, tzinfo=timezone.utc),
    )
    scheme = SimpleNamespace(
        scheme_code="MYS-pm-kisan",
        name="Pradhan Mantri Kisan Samman Nidhi",
        sources=[source],
        review_status=SimpleNamespace(value="candidate"),
        details="Catalogue description.",
        eligibility_text="Catalogue eligibility description.",
        benefits="The catalogue record describes the stored benefit information.",
        documents_text="",
        application_process="",
    )

    class FakeScalars:
        def __iter__(self): return iter([scheme])
    class FakeDB:
        def scalars(self, _statement): return FakeScalars()

    service = ChatService.__new__(ChatService)
    service.db = FakeDB()
    captured = {}
    def fake_answer(msg, lang, passages, basis, intent, history):
        captured["message"] = msg
        captured["basis"] = basis
        captured["intent"] = intent
        captured["history"] = history
        captured["passages"] = passages
        assert len(passages) == 1
        assert passages[0].scheme_code == "MYS-pm-kisan"
        assert passages[0].field == "benefits"
        assert passages[0].verification_status == "candidate"
        assert passages[0].verified is False
        citation = passages[0].to_citation(1, query=msg)
        return Reply(
            "The available catalogue record describes the stored benefit information for PM Kisan.",
            "answered_unverified", intent, lang, citations=[citation],
            caveats=["Candidate source caveat"], verification="unverified",
            meta={"answer_mode": "llm_grounded"},
        )
    service._answer_from_passages = fake_answer

    reply = service._catalogue_answer(
        "What benefits are listed for PM Kisan?", "en",
        [("MYS-pm-kisan", scheme.name)], history=[],
    )
    assert reply is not None
    assert reply.meta["answer_mode"] == "catalogue_synthesis"
    assert reply.meta["evidence_origin"] == "candidate_catalogue"
    assert reply.verification == "unverified"
    assert reply.citations[0]["source_url"] == source.url
    assert any("catalogue" in caveat.casefold() for caveat in reply.caveats)
    assert captured["basis"] == "unverified"

    # When the only requested facet is absent, report the gap explicitly and do not
    # fabricate a citation or call the answer generator with empty evidence.
    missing = service._catalogue_answer(
        "What documents are required for PM Kisan?", "en",
        [("MYS-pm-kisan", scheme.name)], history=[],
    )
    assert missing is not None
    assert missing.status == "no_evidence"
    assert missing.meta["answer_mode"] == "catalogue_missing_fields"
    assert missing.citations == []
    assert "Documents" in missing.text

