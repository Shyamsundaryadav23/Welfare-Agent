"""The LLM-facing tool registry: closed set, strict schemas, identity from the session only, no write path around the workflow."""
import pytest
from sqlalchemy import func, select

from app.chat.tools import REGISTRY, ToolContext, ToolError, dispatch
from app.core.config import get_settings
from app.core.enums import Role
from app.models import CitizenEvent, CitizenState
from tests.chat_helpers import ScriptedLLM
from tests.test_workflow import BASE, EFF_DATE, GOOD, TEXT


@pytest.fixture(autouse=True)
def demo_mode(monkeypatch):
    monkeypatch.setenv("DEMO_MODE", "true")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def ctx(db, demo, make_user, make_stateful_citizen):
    u = make_user(Role.CITIZEN)
    c = make_stateful_citizen(BASE, user=u, days_ago=400)
    return ToolContext(db=db, user=u, settings=get_settings(), llm=ScriptedLLM(json=GOOD)), c


def test_registry_is_a_closed_named_set_with_no_write_or_rule_tools():
    assert set(REGISTRY) == {"search_schemes", "get_scheme_details", "get_citizen_profile", "request_eligibility_assessment", "explain_assessment",
                             "identify_missing_attributes", "compare_schemes", "identify_affected_schemes", "prepare_change_proposal", "get_assessment_history"}
    assert not any(w in n for n in REGISTRY for w in ("create_rule", "edit_rule", "approve", "verify", "delete", "sql", "shell", "commit"))


def test_unknown_tools_and_invalid_arguments_are_rejected(ctx):
    c, _ = ctx
    for name, args, code in [("drop_database", {}, "UNKNOWN_TOOL"), ("search_schemes", {"query": "x"}, "INVALID_ARGUMENTS"),
                             ("search_schemes", {"query": "income", "limit": 999}, "INVALID_ARGUMENTS"),
                             ("compare_schemes", {"scheme_codes": ["only-one"]}, "INVALID_ARGUMENTS"),
                             ("identify_affected_schemes", {"attributes": ["favourite_colour"]}, "UNKNOWN_ATTRIBUTE")]:
        with pytest.raises(ToolError) as e:
            dispatch(c, name, args)
        assert e.value.code == code, name


@pytest.mark.parametrize("name", ["get_citizen_profile", "request_eligibility_assessment", "identify_missing_attributes", "get_assessment_history"])
def test_identity_fields_in_arguments_are_forbidden(ctx, name):
    c, citizen = ctx
    for forged in ({"citizen_id": str(citizen.id)}, {"user_id": str(c.user.id)}):
        with pytest.raises(ToolError) as e:
            dispatch(c, name, forged)
        assert e.value.code == "INVALID_ARGUMENTS"


def test_personal_tools_use_the_session_identity_and_expose_permitted_fields_only(ctx, db):
    c, citizen = ctx
    p = dispatch(c, "get_citizen_profile")
    assert set(p) == {"state_version", "attributes"} and p["attributes"]["annual_household_income"] == 350000
    assert "email" not in str(p) and str(citizen.id) not in str(p)
    res = dispatch(c, "request_eligibility_assessment", {"answers": {}})
    assert res["citizen_name"] == citizen.display_name


def test_non_citizens_and_profileless_users_cannot_use_personal_tools(db, demo, make_user):
    for role, code in ((Role.RESEARCHER, "FORBIDDEN"), (Role.CITIZEN, "NO_PROFILE")):
        c = ToolContext(db=db, user=make_user(role), settings=get_settings())
        with pytest.raises(ToolError) as e:
            dispatch(c, "get_citizen_profile")
        assert e.value.code == code
    assert dispatch(c, "search_schemes", {"query": "Demo"})["schemes"]                       # public catalogue tools need no profile


def test_scheme_tools_search_details_compare_and_dependencies(ctx):
    c, _ = ctx
    codes = [s["scheme_code"] for s in dispatch(c, "search_schemes", {"query": "Demo", "limit": 3})["schemes"]]
    assert codes and dispatch(c, "get_scheme_details", {"scheme_code": codes[0]})["note"]
    assert len(dispatch(c, "compare_schemes", {"scheme_codes": codes[:2]})["schemes"]) == 2
    with pytest.raises(ToolError) as e:
        dispatch(c, "get_scheme_details", {"scheme_code": "NOPE"})
    assert e.value.status == 404
    aff = dispatch(c, "identify_affected_schemes", {"attributes": ["annual_household_income"]})
    assert "annual_household_income" in aff["affected"] and "absence does not prove" in aff["note"]
    assert dispatch(c, "get_assessment_history", {})["transitions"] == []
    assert isinstance(dispatch(c, "identify_missing_attributes")["missing"], list)


def test_prepare_change_proposal_never_writes_state_or_events(ctx, db):
    c, citizen = ctx
    before = (db.scalar(select(func.count()).select_from(CitizenState)), db.scalar(select(func.count()).select_from(CitizenEvent)))
    view = dispatch(c, "prepare_change_proposal", {"text": TEXT})
    assert view["status"] == "awaiting_confirmation"
    db.expire_all()
    assert (db.scalar(select(func.count()).select_from(CitizenState)), db.scalar(select(func.count()).select_from(CitizenEvent))) == before
