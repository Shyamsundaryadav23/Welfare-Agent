from datetime import datetime, timedelta, timezone

import jwt
import pytest

from app.core.enums import Role


def test_liveness(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_readiness_checks_database(client):
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["database"] == "ok"


def test_login_success_and_me(client, make_user):
    u = make_user(Role.CITIZEN, email="a@example.com")
    r = client.post("/api/auth/login", json={"email": "A@Example.com", "password": "correct-horse-battery"})
    assert r.status_code == 200
    body = r.json()
    assert body["token_type"] == "bearer" and body["expires_in"] > 0
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.status_code == 200 and me.json()["email"] == "a@example.com" and me.json()["role"] == "CITIZEN"
    assert "hashed_password" not in me.json()


@pytest.mark.parametrize("email,pw", [("a@example.com", "wrong-password-xx"), ("nobody@example.com", "x")])
def test_login_failures_are_indistinguishable(client, make_user, email, pw):
    make_user(email="a@example.com")
    r = client.post("/api/auth/login", json={"email": email, "password": pw})
    assert r.status_code == 401 and r.json()["detail"] == "Invalid email or password"


def test_inactive_user_cannot_login(client, make_user):
    make_user(email="off@example.com", active=False)
    r = client.post("/api/auth/login", json={"email": "off@example.com", "password": "correct-horse-battery"})
    assert r.status_code == 401


def test_login_validates_input(client):
    assert client.post("/api/auth/login", json={"email": "not-an-email", "password": "x"}).status_code == 422
    assert client.post("/api/auth/login", json={}).status_code == 422


def test_protected_routes_require_token(client):
    for path in ("/api/auth/me", "/api/schemes", "/api/citizens", "/api/users"):
        assert client.get(path).status_code == 401, path


def _token(user_id, secret, exp_delta, role="ADMIN"):
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": str(user_id), "role": role, "iat": now, "exp": now + exp_delta}, secret, "HS256")


def test_expired_and_tampered_tokens_rejected(client, make_user):
    u = make_user()
    expired = _token(u.id, "test-secret-key-test-secret-key-0123456789", timedelta(seconds=-5))
    forged = _token(u.id, "some-other-secret-some-other-secret-0000", timedelta(minutes=5))
    for t in (expired, forged, "garbage.token.value"):
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {t}"}).status_code == 401


def test_role_claim_in_token_is_not_trusted(client, make_user):
    citizen = make_user(Role.CITIZEN)
    forged_admin = _token(citizen.id, "test-secret-key-test-secret-key-0123456789", timedelta(minutes=5), role="ADMIN")
    r = client.get("/api/users", headers={"Authorization": f"Bearer {forged_admin}"})
    assert r.status_code == 403


def test_deactivated_user_token_stops_working(client, make_user, auth, db):
    u = make_user()
    h = auth(u)
    u.is_active = False
    db.commit()
    assert client.get("/api/auth/me", headers=h).status_code == 401


def test_admin_user_management(client, make_user, auth):
    admin, researcher = make_user(Role.ADMIN), make_user(Role.RESEARCHER)
    body = {"email": "new@example.com", "password": "a-long-enough-pass", "role": "RESEARCHER"}
    assert client.post("/api/users", json=body, headers=auth(researcher)).status_code == 403
    assert client.post("/api/users", json=body, headers=auth(admin)).status_code == 201
    assert client.post("/api/users", json=body, headers=auth(admin)).status_code == 409
    short = {**body, "email": "x@example.com", "password": "short"}
    assert client.post("/api/users", json=short, headers=auth(admin)).status_code == 422
    assert client.get("/api/users", headers=auth(researcher)).status_code == 403


def test_passwords_are_hashed(make_user):
    u = make_user(password="correct-horse-battery")
    assert u.hashed_password.startswith("$argon2") and "correct-horse" not in u.hashed_password
