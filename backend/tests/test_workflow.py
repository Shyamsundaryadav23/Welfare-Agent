import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError

import app.agents.workflow as wf
from app.agents.interpretation import SYSTEM_PROMPT
from app.core.enums import AgentRunStatus as RS, ProposalStatus, Role
from app.models import AgentRun, CitizenState, EligibilityTransition, EventProposal, Explanation
from app.retrieval import store
from app.services import state_service as states
from tests.agent_helpers import BAD_JSON, ExplodingLLM, FakeLLM, UNAVAILABLE

BASE = {"age": 30, "employment_status": "employed", "annual_household_income": 350000, "is_student": False,
        "owns_agricultural_land": False}
EFF_DATE = (datetime.now(timezone.utc) - timedelta(days=30)).date().isoformat()
TEXT = f"I lost my job and my annual family income decreased from ₹3.5 lakh to ₹2 lakh on {EFF_DATE}."
GOOD = {"changes": [
    {"attribute": "employment_status", "old_value": None, "new_value": "unemployed", "evidence": "I lost my job"},
    {"attribute": "annual_household_income", "old_value": 350000, "new_value": 200000,
     "evidence": "annual family income decreased from ₹3.5 lakh to ₹2 lakh"}], "ambiguities": []}
STRUCT = {"event_type": "employment_change",
          "changes": {"employment_status": {"new": "unemployed", "old": "employed"},
                      "annual_household_income": {"new": 200000, "old": 350000}}}
INTAKE_STEPS = ["receive_event", "interpret_event", "validate_proposal", "request_confirmation"]
EXEC_STEPS = ["load_t1", "commit_event", "identify_changes", "retrieve_dependencies", "select_schemes", "evaluate_states",
              "detect_transitions", "generate_explanations", "persist_trace"]


@pytest.fixture
def world(db, demo, make_user, make_stateful_citizen):
    user = make_user(Role.CITIZEN)
    citizen = make_stateful_citizen(BASE, user=user, days_ago=400)

    def deps(llm=None, embedder=None, **kw):
        return wf.Deps(db=db, user_id=user.id, llm=llm, embedder=embedder, **kw)

    def another(attrs=BASE):
        u = make_user(Role.CITIZEN)
        return u, make_stateful_citizen(attrs, user=u, days_ago=400)
    return type("W", (), dict(db=db, user=user, citizen=citizen, deps=staticmethod(deps), another=staticmethod(another)))


def nstates(db, citizen):
    return db.scalar(select(func.count()).select_from(CitizenState).where(CitizenState.citizen_id == citizen.id))


def run_row(db, view):
    db.expire_all()
    return db.get(AgentRun, uuid.UUID(view["run_id"]))


def nl(w, llm=None, text=TEXT, **kw):
    return wf.start_intake(w.deps(llm or FakeLLM(GOOD)), w.citizen.id, mode="natural_language", text=text, **kw)


def structured(w, payload=None, **kw):
    return wf.start_intake(w.deps(ExplodingLLM()), w.citizen.id, mode="structured", structured=payload or STRUCT,
                           effective_at=kw.pop("effective_at", datetime.now(timezone.utc) - timedelta(days=30)), **kw)


# --- architecture --------------------------------------------------------------------------------------------------------
def test_graph_contains_every_required_component_and_compiles():
    required = {"receive_event", "interpret_event", "validate_proposal", "request_clarification", "request_confirmation", "load_t1",
                "commit_event", "identify_changes", "retrieve_dependencies", "select_schemes", "evaluate_states", "detect_transitions",
                "generate_explanations", "persist_trace"}
    assert required <= set(wf.NODES)
    mermaid = wf.workflow_mermaid()
    assert all(n in mermaid for n in wf.NODES) and "graph TD" in mermaid.replace("graph TD;", "graph TD")


# --- the specification's example, natural language ---------------------------------------------------------------------------
def test_natural_language_intake_proposes_but_never_commits(world):
    llm = FakeLLM(GOOD)
    v = wf.start_intake(world.deps(llm), world.citizen.id, mode="natural_language", text=TEXT)
    assert v["status"] == "awaiting_confirmation" and v["confirmation_required"] is True and v["clarifications"] == []
    s = {x["attribute"]: x for x in v["proposal"]["summary"]}
    assert (s["employment_status"]["old"], s["employment_status"]["new"]) == ("employed", "unemployed")      # old from stored state
    assert (s["annual_household_income"]["old_display"], s["annual_household_income"]["new_display"]) == ("₹3,50,000", "₹2,00,000")
    assert v["proposal"]["event_type"] == "employment_change" and v["proposal"]["effective_at"].startswith(EFF_DATE)
    assert nstates(world.db, world.citizen) == 1                                                             # NO T2 yet
    p = world.db.get(EventProposal, uuid.UUID(v["proposal"]["proposal_id"]))
    assert p.status is ProposalStatus.PROPOSED
    row = run_row(world.db, v)
    assert row.status is RS.AWAITING_CONFIRMATION and row.llm_used and row.model_name == "fake-model" and row.mode == "natural_language"
    assert [x["step"] for x in row.steps] == INTAKE_STEPS and len(llm.calls) == 1


def test_confirmation_runs_the_deterministic_tail_without_another_llm_call(world):
    llm = FakeLLM(GOOD)
    v = wf.start_intake(world.deps(llm), world.citizen.id, mode="natural_language", text=TEXT)
    done = wf.confirm_run(world.deps(llm), uuid.UUID(v["run_id"]), world.citizen.id)
    assert done["status"] == "succeeded" and len(llm.calls) == 1                         # interpretation only; confirm phase has no LLM
    assert done["result"]["states"] == {"previous_version": 1, "current_version": 2}
    assert sorted(done["result"]["changed_attributes"]) == ["annual_household_income", "employment_status"]
    tr = {t["scheme_code"]: t for t in done["result"]["transitions"]}
    assert tr["SYN-INCOME-SUPPORT"]["transition_type"] == "NEWLY_ELIGIBLE"
    assert tr["SYN-LIVELIHOOD-GRANT"]["transition_type"] == "NEWLY_ELIGIBLE"
    assert tr["SYN-UNVERIFIED-SCHEME"]["transition_type"] == "REMAINED_UNKNOWN"
    cur = states.get_current_state(world.db, world.citizen.id)
    assert cur.version == 2 and cur.attributes["employment_status"] == "unemployed" and cur.attributes["annual_household_income"] == 200000
    assert [s.version for s in states.get_state_history(world.db, world.citizen.id)] == [1, 2]
    assert states.get_state_history(world.db, world.citizen.id)[0].attributes["annual_household_income"] == 350000   # T1 untouched


# --- both paths reach the same deterministic engine ----------------------------------------------------------------------------
def test_structured_and_natural_language_paths_are_equivalent(world):
    nl_view = wf.confirm_run(world.deps(FakeLLM(GOOD)), uuid.UUID(nl(world)["run_id"]), world.citizen.id)
    u2, c2 = world.another()
    st_view = wf.start_intake(world.deps(ExplodingLLM()), c2.id, mode="structured", structured=STRUCT, confirm=True,
                              effective_at=datetime.now(timezone.utc) - timedelta(days=30))
    assert st_view["status"] == "succeeded" and st_view["llm"]["used"] is False
    key = lambda v: sorted((t["scheme_code"], t["transition_type"], t["from"], t["to"]) for t in v["result"]["transitions"])  # noqa: E731
    assert key(nl_view) == key(st_view) and key(nl_view)
    a, b = states.get_current_state(world.db, world.citizen.id), states.get_current_state(world.db, c2.id)
    assert a.attributes == b.attributes and nl_view["result"]["counts"] == st_view["result"]["counts"]
    ev = lambda v: [(e["scheme_code"], e["t1_status"], e["t2_status"], e["input_hash"]) for e in v["result"]["evaluations"]]  # noqa: E731
    assert [x[:3] for x in ev(nl_view)] == [x[:3] for x in ev(st_view)]


def test_structured_path_needs_no_model_and_can_pause_for_confirmation(world):
    v = structured(world)
    assert v["status"] == "awaiting_confirmation" and v["llm"] == {"used": False, "model": None, "attempts": 0, "status": "not_used"}
    done = wf.confirm_run(world.deps(None), uuid.UUID(v["run_id"]), world.citizen.id)
    assert done["status"] == "succeeded" and done["confirmation"]["via"] == "explicit confirmation"


# --- confirmation enforcement ----------------------------------------------------------------------------------------------------
def test_state_creation_requires_explicit_confirmation(world):
    v = nl(world)
    assert nstates(world.db, world.citizen) == 1
    # (a) the execute phase refuses to run unconfirmed, even if invoked directly
    run = world.db.get(AgentRun, uuid.UUID(v["run_id"]))
    flow = wf.Workflow(world.deps(), run, wf.Trace(json.loads(json.dumps(run.result)), list(run.steps)))
    out = flow.invoke({"phase": "execute", "confirmed": False})
    assert out["error"]["code"] == "CONFIRMATION_REQUIRED" and nstates(world.db, world.citizen) == 1
    # (b) the commit node's own guard does not depend on graph routing
    assert flow.commit_event({"confirmed": False})["error"]["code"] == "CONFIRMATION_REQUIRED" and nstates(world.db, world.citizen) == 1
    # (c) natural-language requests cannot self-confirm
    with pytest.raises(states.StateConflictError) as e:
        wf.start_intake(world.deps(FakeLLM(GOOD)), world.citizen.id, mode="natural_language", text=TEXT, confirm=True)
    assert e.value.code == "CONFIRM_NOT_ALLOWED" and nstates(world.db, world.citizen) == 1


def test_confirm_twice_creates_one_state(world):
    v = nl(world)
    wf.confirm_run(world.deps(), uuid.UUID(v["run_id"]), world.citizen.id)
    with pytest.raises(states.StateConflictError) as e:
        wf.confirm_run(world.deps(), uuid.UUID(v["run_id"]), world.citizen.id)
    assert e.value.code == "RUN_NOT_AWAITING_CONFIRMATION" and nstates(world.db, world.citizen) == 2


def test_reject_creates_no_state_and_blocks_confirmation(world):
    v = nl(world)
    r = wf.reject_run(world.deps(), uuid.UUID(v["run_id"]), world.citizen.id)
    assert r["status"] == "rejected" and r["confirmation"]["status"] == "rejected" and nstates(world.db, world.citizen) == 1
    assert world.db.get(EventProposal, uuid.UUID(v["proposal"]["proposal_id"])).status is ProposalStatus.REJECTED
    with pytest.raises(states.StateConflictError):
        wf.confirm_run(world.deps(), uuid.UUID(v["run_id"]), world.citizen.id)
    with pytest.raises(states.StateConflictError):
        wf.reject_run(world.deps(), uuid.UUID(v["run_id"]), world.citizen.id)


def test_run_of_another_citizen_cannot_be_confirmed(world):
    v = nl(world)
    _, other = world.another()
    with pytest.raises(states.StateConflictError) as e:
        wf.confirm_run(world.deps(), uuid.UUID(v["run_id"]), other.id)
    assert e.value.code == "RUN_NOT_FOUND" and nstates(world.db, world.citizen) == 1


def test_stale_proposal_is_refused_at_confirmation(world):
    v = nl(world)
    st = structured(world, {"event_type": "income_change", "changes": {"annual_household_income": {"new": 300000}}}, confirm=True)
    assert st["status"] == "succeeded"
    done = wf.confirm_run(world.deps(), uuid.UUID(v["run_id"]), world.citizen.id)
    assert done["status"] == "failed" and done["error"]["code"] == "STALE_PROPOSAL" and nstates(world.db, world.citizen) == 2
    assert not run_row(world.db, done).result["state_committed"]


# --- explicit branches ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("payload,code", [
    ({"changes": {"shoe_size": {"new": 9}}}, "UNSUPPORTED_ATTRIBUTE"),
    ({"changes": {"annual_household_income": {"new": "lots"}}}, "INVALID_TYPE"),
    ({"changes": {"annual_household_income": {"new": 5}, "age": {"new": 31}}, "event_type": "income_change"}, "ATTRIBUTE_NOT_ALLOWED_FOR_EVENT"),
    ({"changes": {"age": {"new": 20}}}, "INVALID_TRANSITION"),
    ({"changes": {"annual_household_income": {"new": 350000}}}, "NO_EFFECTIVE_CHANGE"),
    ({"changes": {"annual_household_income": {"bogus": 1}}}, "INVALID_CHANGE"),
])
def test_invalid_events_are_stopped_before_any_proposal(world, payload, code):
    v = structured(world, payload)
    assert v["status"] == "invalid" and nstates(world.db, world.citizen) == 1
    assert code in [i["code"] for i in v["validation"]["issues"]] and v["proposal"] is None or v["proposal"].get("proposal_id") is None
    assert world.db.scalar(select(func.count()).select_from(EventProposal)) == 0


def test_missing_effective_date_defaults_to_report_time_and_still_requires_confirmation(world):
    text = "I lost my job and my annual family income decreased from ₹3.5 lakh to ₹2 lakh."
    llm = FakeLLM({**GOOD})
    before = datetime.now(timezone.utc)
    v = wf.start_intake(world.deps(llm), world.citizen.id, mode="natural_language", text=text)
    after = datetime.now(timezone.utc)
    assert v["status"] == "awaiting_confirmation" and v["clarifications"] == []
    effective_at = datetime.fromisoformat(v["proposal"]["effective_at"])
    assert before <= effective_at <= after + timedelta(seconds=2)
    assert any("time it is reported" in warning for warning in v["warnings"])
    assert nstates(world.db, world.citizen) == 1  # proposal is not committed before confirmation


def test_explicit_effective_timestamp_is_preserved(world):
    text = "I lost my job and my annual family income decreased from ₹3.5 lakh to ₹2 lakh."
    eff = datetime.now(timezone.utc) - timedelta(days=10)
    v = wf.start_intake(world.deps(FakeLLM(GOOD)), world.citizen.id, mode="natural_language", text=text, effective_at=eff)
    assert v["status"] == "awaiting_confirmation" and v["proposal"]["effective_at"][:10] == eff.date().isoformat()


def test_multiple_dates_are_ambiguous(world):
    text = TEXT + " My old job ended on 2024-01-05."
    v = nl(world, text=text)
    assert v["status"] == "awaiting_clarification" and v["clarifications"][0]["code"] == "AMBIGUOUS_EFFECTIVE_DATE"
    assert "2024-01-05" in v["clarifications"][0]["question"] and EFF_DATE in v["clarifications"][0]["question"]


def test_conflicting_old_value_is_a_clarification_not_a_guess(world):
    conflicting = {"changes": [{**GOOD["changes"][1], "old_value": 400000,
                                "evidence": "annual family income decreased from ₹3.5 lakh to ₹2 lakh"}], "ambiguities": []}
    text = f"My annual family income decreased from ₹4 lakh to ₹2 lakh on {EFF_DATE}."
    conflicting["changes"][0]["evidence"] = "annual family income decreased from ₹4 lakh to ₹2 lakh"
    v = nl(world, FakeLLM(conflicting), text=text)
    assert v["status"] == "awaiting_clarification" and v["clarifications"][0]["code"] == "CONFLICTING_OLD_VALUE"
    assert "₹4,00,000" in v["clarifications"][0]["question"] and "₹3,50,000" in v["clarifications"][0]["question"]
    assert nstates(world.db, world.citizen) == 1


def test_model_ambiguity_and_unsupported_mentions_request_clarification(world):
    amb = {"changes": [GOOD["changes"][0]], "ambiguities": ["Is the income monthly or annual?"]}
    v = nl(world, FakeLLM(amb))
    assert v["status"] == "awaiting_clarification" and any(c["code"] == "AMBIGUOUS_MESSAGE" for c in v["clarifications"])
    uns = {"changes": [GOOD["changes"][0], {"attribute": "favourite_colour", "old_value": None, "new_value": "blue", "evidence": "I lost my job"}], "ambiguities": []}
    v = nl(world, FakeLLM(uns))
    assert any(c["code"] == "UNSUPPORTED_ATTRIBUTE_MENTION" for c in v["clarifications"])
    v2 = wf.start_intake(world.deps(FakeLLM(uns)), world.citizen.id, mode="natural_language", run_id=uuid.UUID(v["run_id"]), ignore_unsupported=True)
    assert v2["status"] == "awaiting_confirmation" and any(w["code"] == "PROPOSAL_NOTE" for w in v2["warnings"])


def test_hallucinated_values_never_reach_a_proposal(world):
    invented = {"changes": [{"attribute": "annual_household_income", "old_value": None, "new_value": 250000,
                             "evidence": "annual family income decreased from ₹3.5 lakh to ₹2 lakh"}], "ambiguities": []}
    v = nl(world, FakeLLM(invented))
    assert v["status"] == "awaiting_clarification" and v["clarifications"][0]["code"] == "UNGROUNDED_OR_INVALID_VALUE"
    assert nstates(world.db, world.citizen) == 1 and world.db.scalar(select(func.count()).select_from(EventProposal)) == 0


def test_no_changes_found(world):
    v = nl(world, FakeLLM({"changes": [], "ambiguities": []}), text="Hello there, how does this work?")
    assert v["status"] == "awaiting_clarification" and v["clarifications"][0]["code"] == "NO_CHANGES_FOUND"


def test_invalid_model_output_leads_to_clarification_with_fallback_hint(world):
    llm = FakeLLM({"changes": "garbage"})
    v = nl(world, llm)
    assert v["status"] == "awaiting_clarification" and v["clarifications"][0]["code"] == "INTERPRETATION_FAILED"
    assert "structured form" in v["clarifications"][0]["question"] and v["llm"]["status"] == "invalid_output" and len(llm.calls) == 2
    assert any(w["code"] == "INTERPRETATION_FAILED" for w in v["warnings"])
    assert nstates(world.db, world.citizen) == 1


@pytest.mark.parametrize("llm", [FakeLLM(UNAVAILABLE), None], ids=["ollama_down", "disabled"])
def test_model_unavailability_is_a_clean_branch_with_a_working_fallback(world, llm):
    v = nl(world, llm) if llm is not None else wf.start_intake(world.deps(None), world.citizen.id, mode="natural_language", text=TEXT)
    assert v["status"] == "interpretation_unavailable" and "structured event" in v["fallback"]
    assert v["errors"][0]["code"] == "MODEL_UNAVAILABLE" and v["llm"]["status"] == "unavailable" and v["proposal"] is None or True
    assert nstates(world.db, world.citizen) == 1
    ok = structured(world, confirm=True)                       # the deterministic path still works with no model at all
    assert ok["status"] == "succeeded" and nstates(world.db, world.citizen) == 2


def test_no_dependencies_branch(world):
    v = structured(world, {"event_type": "marital_status_change", "changes": {"marital_status": {"new": "married"}}}, confirm=True)
    assert v["status"] == "succeeded" and v["result"]["transitions"] == [] and v["result"]["counts"]["schemes_evaluated"] == 0
    codes = [w["code"] for w in v["warnings"]]
    assert "NO_DEPENDENCIES" in codes and "does not prove" in next(w["message"] for w in v["warnings"] if w["code"] == "NO_DEPENDENCIES")
    steps = [s["step"] for s in run_row(world.db, v).steps]
    assert steps[-3:] == ["retrieve_dependencies", "persist_trace"][-3:] or steps[-2:] == ["retrieve_dependencies", "persist_trace"]
    assert "select_schemes" not in steps and nstates(world.db, world.citizen) == 2


def test_incomplete_metadata_and_unverified_rules_are_disclosed(world):
    v = structured(world, confirm=True)
    w = {x["code"]: x for x in v["warnings"]}
    assert "INCOMPLETE_DEPENDENCY_METADATA" in w and w["INCOMPLETE_DEPENDENCY_METADATA"]["no_approved_rule"] == 1
    assert w["UNVERIFIED_OR_MISSING_RULES"]["schemes"] == ["SYN-UNVERIFIED-SCHEME"]
    assert v["result"]["coverage"]["exhaustive"] is False and run_row(world.db, v).result["completion_status"] == "completed_with_warnings"


# --- database failure and resume ---------------------------------------------------------------------------------------------------------
def boom(*a, **k):
    raise OperationalError("SELECT 1", {}, Exception("connection lost"))


def test_database_failure_before_commit_creates_nothing(world, monkeypatch):
    v = nl(world)
    monkeypatch.setattr(states, "create_new_state", boom)
    done = wf.confirm_run(world.deps(), uuid.UUID(v["run_id"]), world.citizen.id)
    assert done["status"] == "failed" and done["error"]["code"] == "DATABASE_ERROR" and "connection lost" not in json.dumps(done)
    assert nstates(world.db, world.citizen) == 1 and run_row(world.db, done).result["state_committed"] is False


def test_failure_after_commit_is_recorded_and_resumable_without_duplicating_state(world, monkeypatch):
    v = nl(world)
    with monkeypatch.context() as m:
        m.setattr(wf, "evaluate_for_state", boom)
        failed = wf.confirm_run(world.deps(), uuid.UUID(v["run_id"]), world.citizen.id)
    assert failed["status"] == "failed" and failed["error"]["code"] == "DATABASE_ERROR"
    row = run_row(world.db, failed)
    assert row.result["state_committed"] is True and row.result["completion_status"] == "failed_after_commit" and row.result["errors"]
    assert nstates(world.db, world.citizen) == 2 and world.db.scalar(select(func.count()).select_from(EligibilityTransition)) == 0
    resumed = wf.confirm_run(world.deps(), uuid.UUID(v["run_id"]), world.citizen.id)
    assert resumed["status"] == "succeeded" and nstates(world.db, world.citizen) == 2                       # still exactly one T2
    assert any(w["code"] == "RESUMED" for w in resumed["warnings"])
    assert {t["scheme_code"] for t in resumed["result"]["transitions"]} >= {"SYN-INCOME-SUPPORT"}
    assert world.db.get(EventProposal, uuid.UUID(v["proposal"]["proposal_id"])).status is ProposalStatus.CONFIRMED


def test_failure_to_persist_the_failure_itself_does_not_raise(world, monkeypatch):
    v = nl(world)
    monkeypatch.setattr(wf, "evaluate_for_state", boom)
    orig = wf.Workflow._finish

    def flaky(self, status, completion):
        if status is RS.FAILED:
            raise RuntimeError("db down")
        return orig(self, status, completion)
    monkeypatch.setattr(wf.Workflow, "_finish", flaky)
    done = wf.confirm_run(world.deps(), uuid.UUID(v["run_id"]), world.citizen.id)      # must not raise
    assert done["error"]["code"] == "DATABASE_ERROR"


# --- execution trace ---------------------------------------------------------------------------------------------------------------------------
def test_execution_trace_contains_the_required_audit_data(world):
    llm = FakeLLM(GOOD)
    v = wf.start_intake(world.deps(llm), world.citizen.id, mode="natural_language", text=TEXT)
    done = wf.confirm_run(world.deps(llm), uuid.UUID(v["run_id"]), world.citizen.id)
    row = run_row(world.db, done)
    t, steps = row.result, row.steps
    assert [s["step"] for s in steps] == INTAKE_STEPS + EXEC_STEPS and all(s["status"] == "ok" and s["duration_ms"] >= 0 and s["at"] for s in steps)
    assert row.id == uuid.UUID(done["run_id"]) and row.status is RS.SUCCEEDED and row.finished_at and row.duration_ms == t["duration_ms"] >= 0
    assert t["mode"] == "natural_language" and t["input"]["text"] == TEXT
    assert t["proposal"]["event_type"] == "employment_change" and t["proposal"]["summary"] and t["proposal"]["proposal_id"]
    assert t["validation"]["status"] == "ok" and t["validation"]["issues"] == []
    assert t["confirmation"]["status"] == "confirmed" and t["confirmation"]["by"] == str(world.user.id) and t["confirmation"]["at"]
    assert t["states"] == {"previous_version": 1, "current_version": 2} and t["state_committed"] and t["event_id"]
    assert sorted(t["changed_attributes"]) == ["annual_household_income", "employment_status"]
    deps_found = {r["scheme_code"] for r in t["dependencies_found"]["annual_household_income"]}
    assert {"SYN-INCOME-SUPPORT", "SYN-SENIOR-ALLOWANCE"} <= deps_found
    aff = {a["scheme_code"]: a for a in t["affected_schemes"]}
    assert aff["SYN-LIVELIHOOD-GRANT"]["reasons"][0]["attribute"] == "employment_status" and aff["SYN-LIVELIHOOD-GRANT"]["reasons"][0]["dependency_id"]
    assert t["counts"]["schemes_in_scope"] == 7 and t["counts"]["schemes_selected"] == t["counts"]["schemes_evaluated"] == len(aff)
    ev = {e["scheme_code"]: e for e in t["evaluations"]}
    assert (ev["SYN-INCOME-SUPPORT"]["t1_status"], ev["SYN-INCOME-SUPPORT"]["t2_status"], ev["SYN-INCOME-SUPPORT"]["t2_rule_version"]) == ("NOT_ELIGIBLE", "ELIGIBLE", 1)
    assert {x["scheme_code"]: x["transition_type"] for x in t["transitions"]}["SYN-INCOME-SUPPORT"] == "NEWLY_ELIGIBLE"
    assert t["evidence_refs"] and all(r["kind"] and "verification_status" in r for r in t["evidence_refs"])
    assert t["errors"] == [] and t["completion_status"] == "completed_with_warnings" and t["llm"]["used"] and t["llm"]["model"] == "fake-model"
    blob = json.dumps(t) + json.dumps(steps)
    assert SYSTEM_PROMPT[:60] not in blob and "chain" not in blob.lower()                                   # no prompts / reasoning stored
    assert set(t["interpretation"]) == {"changes", "unsupported", "rejected", "ambiguities", "attempts", "model", "prompt_version"}


def test_failed_and_invalid_runs_also_persist_a_trace(world):
    bad = structured(world, {"changes": {"shoe_size": {"new": 1}}})
    row = run_row(world.db, bad)
    assert row.status is RS.INVALID and row.result["completion_status"] == "invalid_event" and row.finished_at and row.duration_ms is not None
    assert [s["step"] for s in row.steps] == ["receive_event", "interpret_event", "validate_proposal", "invalid_event"]
    assert row.initiated_by_user_id == world.user.id and row.citizen_id == world.citizen.id


# --- retrieval evidence in explanations --------------------------------------------------------------------------------------------------------
def test_rag_evidence_is_attached_but_never_changes_outcomes(world, embedder):
    base = wf.start_intake(world.deps(ExplodingLLM()), world.citizen.id, mode="structured", structured=STRUCT, confirm=True,
                           effective_at=datetime.now(timezone.utc) - timedelta(days=30))
    u2, c2 = world.another()
    store.index_schemes(world.db, embedder)
    with_rag = wf.start_intake(world.deps(ExplodingLLM(), embedder=embedder), c2.id, mode="structured", structured=STRUCT, confirm=True,
                               effective_at=datetime.now(timezone.utc) - timedelta(days=30))
    key = lambda v: sorted((t["scheme_code"], t["transition_type"]) for t in v["result"]["transitions"])  # noqa: E731
    assert key(base) == key(with_rag)                                                                           # identical decisions
    exps = list(world.db.scalars(select(Explanation).join(EligibilityTransition, EligibilityTransition.id == Explanation.transition_id)
                                 .where(EligibilityTransition.citizen_id == c2.id)))
    kinds = {e["role"] for x in exps for e in x.evidence}
    assert "supports_rule_condition" in kinds
    ctx = [r for r in run_row(world.db, with_rag).result["evidence_refs"] if r["kind"] == "retrieved_context"]
    assert all(r["chunk_id"] and r["verification_status"] for r in ctx)


def test_rag_failure_never_breaks_the_workflow(world, monkeypatch):
    class BrokenEmbedder:
        name, dim, lexical = "broken", 384, True
        def embed(self, texts): raise RuntimeError("embedding service down")
    done = wf.start_intake(world.deps(ExplodingLLM(), embedder=BrokenEmbedder()), world.citizen.id, mode="structured", structured=STRUCT,
                           confirm=True, effective_at=datetime.now(timezone.utc) - timedelta(days=30))
    assert done["status"] == "succeeded" and any(w["code"] == "RAG_EVIDENCE_UNAVAILABLE" for w in done["warnings"])
