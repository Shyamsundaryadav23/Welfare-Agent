import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.core.enums import Role


def iso(days_ago=1):
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()


def body(new=240000, old=320000, confirm=False, etype="income_change", **kw):
    ch = {"new": new}
    if old is not None:
        ch["old"] = old
    return {"event_type": etype, "effective_at": iso(), "changes": {"annual_household_income": ch}, "confirm": confirm, **kw}


@pytest.fixture
def setup(client, demo, make_user, make_stateful_citizen, auth):
    owner = make_user(Role.CITIZEN)
    citizen = make_stateful_citizen({"age": 30, "annual_household_income": 320000}, user=owner)
    return dict(owner=owner, citizen=citizen, h=auth(owner), cid=str(citizen.id))


# --- authentication / ownership ---------------------------------------------------------------------------------------------
def test_endpoints_require_authentication(client, setup):
    cid = setup["cid"]
    for method, path, kw in [("post", f"/api/citizens/{cid}/events", {"json": body()}),
                             ("get", f"/api/citizens/{cid}/transitions", {}), ("get", f"/api/citizens/{cid}/event-proposals", {}),
                             ("post", "/api/eligibility/evaluate", {"json": {"citizen_id": cid}}),
                             ("get", "/api/dependencies/age", {}), ("get", "/api/dependency-coverage", {}),
                             ("get", "/api/schemes/SYN-INCOME-SUPPORT/rules", {})]:
        assert getattr(client, method)(path, **kw).status_code == 401, path


def test_other_citizen_cannot_use_my_record(client, setup, make_user, auth):
    other = auth(make_user(Role.CITIZEN))
    cid = setup["cid"]
    assert client.post(f"/api/citizens/{cid}/events", json=body(), headers=other).status_code == 404
    assert client.get(f"/api/citizens/{cid}/transitions", headers=other).status_code == 404
    assert client.get(f"/api/citizens/{cid}/event-proposals", headers=other).status_code == 404
    assert client.post("/api/eligibility/evaluate", json={"citizen_id": cid}, headers=other).status_code == 404
    pid = client.post(f"/api/citizens/{cid}/events", json=body(), headers=setup["h"]).json()["proposal"]["id"]
    assert client.post(f"/api/citizens/{cid}/event-proposals/{pid}/confirm", headers=other).status_code == 404
    assert client.post(f"/api/citizens/{cid}/event-proposals/{pid}/reject", headers=other).status_code == 404


def test_proposal_id_from_another_citizen_is_not_usable(client, setup, make_user, make_stateful_citizen, auth):
    u2 = make_user(Role.CITIZEN)
    c2 = make_stateful_citizen({"age": 30, "annual_household_income": 320000}, user=u2)
    pid = client.post(f"/api/citizens/{c2.id}/events", json=body(), headers=auth(u2)).json()["proposal"]["id"]
    assert client.post(f"/api/citizens/{setup['cid']}/event-proposals/{pid}/confirm", headers=setup["h"]).status_code == 404


def test_researcher_may_act_only_on_synthetic_citizens(client, setup, make_user, make_stateful_citizen, auth):
    r = auth(make_user(Role.RESEARCHER))
    assert client.post(f"/api/citizens/{setup['cid']}/events", json=body(), headers=r).status_code == 201
    real = make_stateful_citizen({"age": 30, "annual_household_income": 320000}, synthetic=False)
    assert client.post(f"/api/citizens/{real.id}/events", json=body(), headers=r).status_code == 404


# --- propose / confirm workflow -----------------------------------------------------------------------------------------------
def test_proposal_changes_nothing_until_confirmed(client, setup):
    cid, h = setup["cid"], setup["h"]
    r = client.post(f"/api/citizens/{cid}/events", json=body(), headers=h)
    assert r.status_code == 201 and r.json()["proposal"]["status"] == "proposed" and r.json()["new_state"] is None
    assert len(client.get(f"/api/citizens/{cid}/states", headers=h).json()) == 1
    assert client.get(f"/api/citizens/{cid}/transitions", headers=h).json() == []
    pid = r.json()["proposal"]["id"]
    c = client.post(f"/api/citizens/{cid}/event-proposals/{pid}/confirm", headers=h)
    assert c.status_code == 200
    out = c.json()
    assert out["proposal"]["status"] == "confirmed" and out["new_state"]["version"] == 2
    assert out["new_state"]["attributes"]["annual_household_income"] == 240000
    assert out["pipeline"]["status"] == "succeeded" and out["pipeline"]["exhaustive"] is False
    assert out["pipeline"]["coverage"]["no_approved_rule_count"] == 1
    states = client.get(f"/api/citizens/{cid}/states", headers=h).json()
    assert [s["version"] for s in states] == [1, 2] and states[0]["attributes"]["annual_household_income"] == 320000
    assert [e["event_type"] for e in client.get(f"/api/citizens/{cid}/events", headers=h).json()] == ["initial_state", "income_change"]


def test_confirm_in_one_step_returns_transitions_with_explanations(client, setup):
    out = client.post(f"/api/citizens/{setup['cid']}/events", json=body(confirm=True), headers=setup["h"]).json()
    tr = {t["scheme_code"]: t for t in out["transitions"]}
    t = tr["SYN-INCOME-SUPPORT"]
    assert t["transition_type"] == "NEWLY_ELIGIBLE" and (t["from_result"], t["to_result"]) == ("NOT_ELIGIBLE", "ELIGIBLE")
    assert "failed for T1 and passed for T2" in t["explanation"] and "₹3,20,000" in t["explanation"] and "₹2,40,000" in t["explanation"]
    assert tr["SYN-UNVERIFIED-SCHEME"]["transition_type"] == "REMAINED_UNKNOWN"
    listed = client.get(f"/api/citizens/{setup['cid']}/transitions", headers=setup["h"]).json()
    assert {x["id"] for x in listed} == {x["id"] for x in out["transitions"]}
    f = client.get(f"/api/citizens/{setup['cid']}/transitions?transition_type=NEWLY_ELIGIBLE", headers=setup["h"]).json()
    assert [x["scheme_code"] for x in f] == ["SYN-INCOME-SUPPORT"]
    f = client.get(f"/api/citizens/{setup['cid']}/transitions?scheme_code=SYN-SENIOR-ALLOWANCE", headers=setup["h"]).json()
    assert [x["scheme_code"] for x in f] == ["SYN-SENIOR-ALLOWANCE"]
    assert client.get(f"/api/citizens/{setup['cid']}/transitions?transition_type=BOGUS", headers=setup["h"]).status_code == 422


@pytest.mark.parametrize("patch,code", [
    ({"changes": {"annual_household_income": {"new": 240000, "old": 5}}}, "CONTRADICTORY_OLD_VALUE"),
    ({"changes": {"annual_household_income": {"new": "lots"}}}, "INVALID_TYPE"),
    ({"changes": {"annual_household_income": {"new": -1}}}, "OUT_OF_RANGE"),
    ({"changes": {"shoe_size": {"new": 9}}}, "UNSUPPORTED_ATTRIBUTE"),
    ({"changes": {"age": {"new": 31}}}, "ATTRIBUTE_NOT_ALLOWED_FOR_EVENT"),
    ({"changes": {"annual_household_income": {"new": 320000}}}, "NO_EFFECTIVE_CHANGE"),
    ({"event_type": "teleport"}, "UNSUPPORTED_EVENT_TYPE"),
    ({"effective_at": (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()}, "EFFECTIVE_DATE_IN_FUTURE"),
    ({"effective_at": iso(days_ago=900)}, "EVENT_BEFORE_CURRENT_STATE"),
])
def test_invalid_events_get_structured_422_and_change_nothing(client, setup, patch, code):
    cid, h = setup["cid"], setup["h"]
    r = client.post(f"/api/citizens/{cid}/events", json={**body(), **patch}, headers=h)
    assert r.status_code == 422, r.text
    assert code in [e["code"] for e in r.json()["detail"]["errors"]]
    assert client.get(f"/api/citizens/{cid}/event-proposals", headers=h).json() == []
    assert len(client.get(f"/api/citizens/{cid}/states", headers=h).json()) == 1


@pytest.mark.parametrize("payload", [{}, {"event_type": "income_change"}, {"event_type": "x", "effective_at": "not-a-date", "changes": {"a": {"new": 1}}},
                                     {"event_type": "income_change", "effective_at": iso(), "changes": {}},
                                     {"event_type": "income_change", "effective_at": iso(), "changes": {"a": {"new": 1}}, "note": "x" * 2000}])
def test_malformed_bodies_are_rejected_by_schema(client, setup, payload):
    assert client.post(f"/api/citizens/{setup['cid']}/events", json=payload, headers=setup["h"]).status_code == 422


def test_double_confirm_and_stale_proposal_are_409(client, setup):
    cid, h = setup["cid"], setup["h"]
    a = client.post(f"/api/citizens/{cid}/events", json=body(new=240000), headers=h).json()["proposal"]["id"]
    b = client.post(f"/api/citizens/{cid}/events", json=body(new=200000, old=None), headers=h).json()["proposal"]["id"]
    assert client.post(f"/api/citizens/{cid}/event-proposals/{a}/confirm", headers=h).status_code == 200
    again = client.post(f"/api/citizens/{cid}/event-proposals/{a}/confirm", headers=h)
    assert again.status_code == 409 and again.json()["detail"]["code"] == "PROPOSAL_NOT_PENDING"
    stale = client.post(f"/api/citizens/{cid}/event-proposals/{b}/confirm", headers=h)
    assert stale.status_code == 409 and stale.json()["detail"]["code"] == "STALE_PROPOSAL"


def test_reject_and_list_proposals(client, setup):
    cid, h = setup["cid"], setup["h"]
    pid = client.post(f"/api/citizens/{cid}/events", json=body(), headers=h).json()["proposal"]["id"]
    assert client.post(f"/api/citizens/{cid}/event-proposals/{pid}/reject", headers=h).json()["status"] == "rejected"
    assert client.post(f"/api/citizens/{cid}/event-proposals/{pid}/reject", headers=h).status_code == 409
    assert client.post(f"/api/citizens/{cid}/event-proposals/{pid}/confirm", headers=h).status_code == 409
    assert [p["status"] for p in client.get(f"/api/citizens/{cid}/event-proposals", headers=h).json()] == ["rejected"]
    assert client.get(f"/api/citizens/{cid}/event-proposals?status=proposed", headers=h).json() == []
    assert client.post(f"/api/citizens/{cid}/event-proposals/{uuid.uuid4()}/confirm", headers=h).status_code == 404


# --- evaluate ---------------------------------------------------------------------------------------------------------------------
def test_evaluate_current_state_returns_full_audit_record(client, setup):
    r = client.post("/api/eligibility/evaluate", json={"citizen_id": setup["cid"], "scheme_codes": ["SYN-INCOME-SUPPORT"]}, headers=setup["h"])
    assert r.status_code == 200
    out = r.json()
    assert out["state_version"] == 1 and out["persisted"] is False
    res = out["results"][0]
    assert res["status"] == "NOT_ELIGIBLE" and res["rule_version"] == 1 and res["rule_status"] == "approved" and res["authoritative"]
    assert len(res["failed_conditions"]) == 1 and len(res["passed_conditions"]) == 1 and res["unknown_conditions"] == []
    assert res["sources"][0]["url"].startswith("synthetic://") and res["evaluated_at"] and res["input_hash"] and res["reason_codes"]
    cond = next(c for c in res["conditions"] if c["attribute"] == "annual_household_income")
    assert (cond["actual"], cond["expected"], cond["outcome"], cond["reason_code"]) == (320000, 300000, "FAILED", "CONDITION_FAILED")


def test_evaluate_defaults_to_schemes_with_rules_and_does_not_persist(client, setup, db):
    from sqlalchemy import func, select
    from app.models import EligibilityEvaluation
    out = client.post("/api/eligibility/evaluate", json={"citizen_id": setup["cid"]}, headers=setup["h"]).json()
    assert len(out["results"]) == 7
    unv = next(r for r in out["results"] if r["scheme_code"] == "SYN-UNVERIFIED-SCHEME")
    assert unv["status"] == "UNKNOWN" and unv["provisional_status"] == "NOT_ELIGIBLE" and not unv["authoritative"]
    assert db.scalar(select(func.count()).select_from(EligibilityEvaluation)) == 0
    client.post("/api/eligibility/evaluate", json={"citizen_id": setup["cid"], "persist": True}, headers=setup["h"])
    assert db.scalar(select(func.count()).select_from(EligibilityEvaluation)) == 7


def test_evaluate_historical_state_version_and_errors(client, setup):
    cid, h = setup["cid"], setup["h"]
    client.post(f"/api/citizens/{cid}/events", json=body(confirm=True), headers=h)
    v1 = client.post("/api/eligibility/evaluate", json={"citizen_id": cid, "state_version": 1, "scheme_codes": ["SYN-INCOME-SUPPORT"]}, headers=h).json()
    v2 = client.post("/api/eligibility/evaluate", json={"citizen_id": cid, "scheme_codes": ["SYN-INCOME-SUPPORT"]}, headers=h).json()
    assert (v1["results"][0]["status"], v2["results"][0]["status"]) == ("NOT_ELIGIBLE", "ELIGIBLE") and v2["state_version"] == 2
    assert client.post("/api/eligibility/evaluate", json={"citizen_id": cid, "state_version": 99}, headers=h).status_code == 404
    unknown = client.post("/api/eligibility/evaluate", json={"citizen_id": cid, "scheme_codes": ["NOPE"]}, headers=h)
    assert unknown.status_code == 404 and unknown.json()["detail"]["codes"] == ["NOPE"]
    assert client.post("/api/eligibility/evaluate", json={"citizen_id": cid, "state_version": 0}, headers=h).status_code == 422
    assert client.post("/api/eligibility/evaluate", json={"citizen_id": str(uuid.uuid4())}, headers=h).status_code == 404


def test_evaluate_citizen_without_state_is_409(client, db, make_user, auth, demo):
    from app.models import Citizen
    u = make_user(Role.CITIZEN)
    c = Citizen(synthetic_ref="NS", display_name="x", user_id=u.id)
    db.add(c)
    db.commit()
    r = client.post("/api/eligibility/evaluate", json={"citizen_id": str(c.id)}, headers=auth(u))
    assert r.status_code == 409 and r.json()["detail"]["code"] == "NO_STATE"


# --- dependencies & rules ---------------------------------------------------------------------------------------------------------------
def test_dependencies_endpoint(client, setup):
    h = setup["h"]
    r = client.get("/api/dependencies/annual_household_income", headers=h)
    assert r.status_code == 200
    out = r.json()
    assert out["unit"] == "INR/year" and out["exhaustive"] is False and out["coverage"]["no_approved_rule_count"] == 1
    assert [d["scheme_code"] for d in out["dependencies"]] == ["SYN-INCOME-SUPPORT", "SYN-SENIOR-ALLOWANCE", "SYN-STUDENT-STIPEND", "SYN-UNVERIFIED-SCHEME"]
    assert client.get("/api/dependencies/shoe_size", headers=h).status_code == 404
    assert client.get("/api/dependencies/age?include_unapproved=true", headers=h).status_code == 403       # citizens: approved only


def test_researcher_can_see_unapproved_dependencies(client, setup, make_user, auth, db):
    from sqlalchemy import select
    from app.core.enums import ReviewStatus
    from app.models import SchemeDependency
    dep = db.scalar(select(SchemeDependency).where(SchemeDependency.attribute == "age"))
    dep.status = ReviewStatus.CANDIDATE
    db.commit()
    r = auth(make_user(Role.RESEARCHER))
    assert len(client.get("/api/dependencies/age?include_unapproved=true", headers=r).json()["dependencies"]) > len(
        client.get("/api/dependencies/age", headers=r).json()["dependencies"])


def test_dependency_coverage_endpoint(client, setup):
    out = client.get("/api/dependency-coverage", headers=setup["h"]).json()
    assert out["total_schemes"] == 7 and out["covered_count"] == 6 and out["exhaustive"] is False and out["disclosures"]


def test_scheme_rules_expose_explicit_group_structure(client, setup):
    r = client.get("/api/schemes/SYN-LIVELIHOOD-GRANT/rules", headers=setup["h"])
    assert r.status_code == 200
    rule = r.json()[0]
    assert rule["version"] == 1 and rule["status"] == "approved"
    root = rule["root"]
    assert root["type"] == "group" and root["operator"] == "AND"
    ops = sorted(c["operator"] for c in root["children"] if c["type"] == "group")
    assert ops == ["NOT", "OR"]
    cond = next(c for c in root["children"] if c["type"] == "condition")
    assert {"attribute", "operator", "value", "value_type", "unit", "status", "source"} <= set(cond) and cond["unit"] == "years"
    assert client.get("/api/schemes/NOPE/rules", headers=setup["h"]).status_code == 404
    detail = client.get("/api/schemes/SYN-LIVELIHOOD-GRANT", headers=setup["h"]).json()
    assert detail["rules"][0]["root"]["operator"] == "AND"
