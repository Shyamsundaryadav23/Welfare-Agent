from sqlalchemy import func, select

from app.core.enums import Role
from app.models import Citizen, CitizenEvent, CitizenState, EligibilityEvaluation, User


def register(client, **overrides):
    body = {
        "email": "new-citizen@example.com",
        "password": "a-secure-password-123",
        "display_name": "  A Citizen  ",
        "attributes": {"age": 31, "annual_household_income": 240000},
    }
    body.update(overrides)
    return client.post("/api/auth/register", json=body)


def test_registration_creates_real_citizen_state_and_rule_evaluations(client, db, demo):
    response = register(client)
    assert response.status_code == 201, response.text

    user = db.scalar(select(User).where(User.email == "new-citizen@example.com"))
    assert user is not None
    assert user.role is Role.CITIZEN
    assert user.hashed_password.startswith("$argon2")
    assert "a-secure-password-123" not in user.hashed_password

    citizen = db.scalar(select(Citizen).where(Citizen.user_id == user.id))
    assert citizen is not None and not citizen.is_synthetic
    assert citizen.display_name == "A Citizen"
    states = list(db.scalars(select(CitizenState).where(CitizenState.citizen_id == citizen.id)))
    assert len(states) == 1 and states[0].version == 1
    assert states[0].attributes == {"age": 31, "annual_household_income": 240000}
    events = list(db.scalars(select(CitizenEvent).where(CitizenEvent.citizen_id == citizen.id)))
    assert len(events) == 1 and events[0].event_type == "initial_state"
    assert states[0].source_event_id == events[0].id

    evaluations = list(db.scalars(
        select(EligibilityEvaluation).where(
            EligibilityEvaluation.citizen_id == citizen.id,
            EligibilityEvaluation.state_id == states[0].id,
        )
    ))
    assert evaluations

    headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
    assert client.get("/api/citizens/me", headers=headers).json()["is_synthetic"] is False
    result_response = client.get(f"/api/citizens/{citizen.id}/evaluations", headers=headers)
    assert result_response.status_code == 200
    result = result_response.json()[0]
    assert result["scheme_code"] and result["scheme_name"]
    assert result["state_id"] == str(states[0].id)
    assert isinstance(result["authoritative"], bool)
    assert "sources" in result["detail"]


def test_registration_rejects_duplicate_email_without_creating_more_history(client, db):
    first = register(client)
    assert first.status_code == 201, first.text
    duplicate = register(client, email="NEW-CITIZEN@example.com")
    assert duplicate.status_code == 409
    assert db.scalar(select(func.count()).select_from(User)) == 1
    assert db.scalar(select(func.count()).select_from(Citizen)) == 1
    assert db.scalar(select(func.count()).select_from(CitizenState)) == 1
    assert db.scalar(select(func.count()).select_from(CitizenEvent)) == 1


def test_registration_supports_empty_partial_profile_and_normalizes_display_name(client, db):
    response = register(client, attributes={}, display_name=" Ab ")
    assert response.status_code == 201, response.text
    citizen = db.scalar(select(Citizen))
    state = db.scalar(select(CitizenState))
    event = db.scalar(select(CitizenEvent))
    assert citizen.display_name == "Ab"
    assert state.version == 1 and state.attributes == {}
    assert event.event_type == "initial_state"


def test_registration_validates_attributes_and_rejects_protected_fields(client):
    invalid_profiles = [
        {"attributes": {"annual_household_income": -1}},
        {"attributes": {"age": 30.5}},
        {"attributes": {"unknown_attribute": 1}},
        {"attributes": {"social_category": "not-a-category"}},
        {"role": "ADMIN"},
        {"is_synthetic": True},
    ]
    for fields in invalid_profiles:
        response = register(client, **fields)
        assert response.status_code == 422, (fields, response.text)

    assert register(client, email="not-an-email").status_code == 422
    assert register(client, password="too-short").status_code == 422
