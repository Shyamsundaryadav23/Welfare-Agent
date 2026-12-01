import pytest
from datetime import datetime, timedelta, timezone

from app.core.enums import Role


@pytest.fixture(autouse=True)
def demo_mode_for_request(monkeypatch):
    monkeypatch.setenv("DEMO_MODE", "true")
    from app.core.config import get_settings
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_citizen_can_check_own_profile_and_receive_missing_field_question(
    client, demo, make_user, make_stateful_citizen, auth,
):
    user = make_user(Role.CITIZEN)
    citizen = make_stateful_citizen({"age": 30}, user=user)

    response = client.post("/api/eligibility/me", headers=auth(user), json={"question": "Which schemes can I get?"})

    assert response.status_code == 200, response.text
    result = response.json()
    assert result["citizen_name"] == citizen.display_name
    assert result["state_version"] == 1
    assert "annual_household_income" in {q["attribute"] for q in result["questions"]}
    assert any(s["scheme_code"] == "SYN-INCOME-SUPPORT" and s["status"] == "UNKNOWN" for s in result["results"])
    assert any("fictional" in caveat.lower() for caveat in result["caveats"])


def test_followup_answers_are_temporary_and_rule_engine_controls_result(
    client, demo, make_user, make_stateful_citizen, auth,
):
    user = make_user(Role.CITIZEN)
    citizen = make_stateful_citizen({"age": 30}, user=user)
    headers = auth(user)

    response = client.post("/api/eligibility/me", headers=headers, json={
        "question": "Check my eligibility",
        "answers": {"annual_household_income": 240000},
    })

    assert response.status_code == 200, response.text
    result = response.json()
    income_support = next(s for s in result["results"] if s["scheme_code"] == "SYN-INCOME-SUPPORT")
    assert result["temporary_answers_used"] is True
    assert income_support["status"] == "ELIGIBLE"
    assert client.get(f"/api/citizens/{citizen.id}/states", headers=headers).json()[0]["attributes"] == {"age": 30}


def test_followup_answers_are_validated_and_must_answer_a_requested_field(
    client, demo, make_user, make_stateful_citizen, auth,
):
    user = make_user(Role.CITIZEN)
    make_stateful_citizen({"age": 30}, user=user)
    headers = auth(user)

    invalid_type = client.post("/api/eligibility/me", headers=headers, json={
        "question": "Check my eligibility",
        "answers": {"annual_household_income": "low"},
    })
    assert invalid_type.status_code == 422
    assert any(error["attribute"] == "annual_household_income" for error in invalid_type.json()["detail"]["errors"])

    not_requested = client.post("/api/eligibility/me", headers=headers, json={
        "question": "Check my eligibility",
        "answers": {"age": 31},
    })
    assert not_requested.status_code == 422
    assert any(error["attribute"] == "age" for error in not_requested.json()["detail"]["errors"])


def test_eligibility_chat_is_citizen_only_and_uses_linked_profile(
    client, db, demo, make_user, make_stateful_citizen, auth,
):
    researcher = make_user(Role.RESEARCHER)
    assert client.post("/api/eligibility/me", headers=auth(researcher),
                       json={"question": "Which schemes can I get?"}).status_code == 403

    citizen_user = make_user(Role.CITIZEN)
    own_citizen = make_stateful_citizen({"age": 25}, user=citizen_user, synthetic=True)
    other_citizen = make_stateful_citizen({"age": 80}, synthetic=True)
    own_citizen.display_name = "Own Citizen"
    other_citizen.display_name = "Different Citizen"
    db.commit()
    response = client.post("/api/eligibility/me", headers=auth(citizen_user),
                           json={"question": "Which schemes can I get?", "citizen_id": str(other_citizen.id)})
    assert response.status_code == 200, response.text
    assert response.json()["citizen_name"] == own_citizen.display_name


def test_eligibility_chat_requires_authentication(client):
    response = client.post("/api/eligibility/me", json={"question": "Which schemes can I get?"})
    assert response.status_code == 401


def test_chat_change_endpoint_uses_only_authenticated_citizens_linked_profile(
    client, make_user, make_stateful_citizen, auth,
):
    user = make_user(Role.CITIZEN)
    own = make_stateful_citizen({"age": 30, "annual_household_income": 320000}, user=user)
    other = make_stateful_citizen({"age": 40, "annual_household_income": 500000})
    effective_at = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()

    response = client.post("/api/agent/me/events", headers=auth(user), json={
        "citizen_id": str(other.id),
        "effective_at": effective_at,
        "structured": {"event_type": "income_change", "changes": {"annual_household_income": {"new": 240000}}},
    })

    assert response.status_code == 201, response.text
    assert response.json()["citizen_id"] == str(own.id)


def test_chat_change_endpoint_is_citizen_only(client, make_user, auth):
    researcher = make_user(Role.RESEARCHER)
    response = client.post("/api/agent/me/events", headers=auth(researcher), json={
        "effective_at": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(),
        "structured": {"changes": {"age": {"new": 35}}},
    })
    assert response.status_code == 403
