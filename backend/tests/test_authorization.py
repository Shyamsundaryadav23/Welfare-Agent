import uuid

from app.core.enums import Role


def test_citizen_reads_own_data(client, make_user, make_citizen, auth):
    u = make_user(Role.CITIZEN)
    c = make_citizen(u)
    h = auth(u)
    assert client.get("/api/citizens/me", headers=h).json()["id"] == str(c.id)
    for sub in ("", "/states", "/events", "/evaluations"):
        assert client.get(f"/api/citizens/{c.id}{sub}", headers=h).status_code == 200, sub


def test_citizen_cannot_read_another_citizen(client, make_user, make_citizen, auth):
    owner, intruder = make_user(Role.CITIZEN), make_user(Role.CITIZEN)
    victim = make_citizen(owner)
    make_citizen(intruder)
    h = auth(intruder)
    for sub in ("", "/states", "/events", "/evaluations"):
        r = client.get(f"/api/citizens/{victim.id}{sub}", headers=h)
        assert r.status_code == 404, sub  # 404, not 403: existence is not disclosed
    assert [c["id"] for c in client.get("/api/citizens", headers=h).json()] != [str(victim.id)]
    assert len(client.get("/api/citizens", headers=h).json()) == 1


def test_nonexistent_and_foreign_look_identical(client, make_user, make_citizen, auth):
    owner, intruder = make_user(), make_user()
    victim = make_citizen(owner)
    h = auth(intruder)
    a = client.get(f"/api/citizens/{victim.id}", headers=h)
    b = client.get(f"/api/citizens/{uuid.uuid4()}", headers=h)
    assert (a.status_code, a.json()) == (b.status_code, b.json())


def test_researcher_sees_only_synthetic(client, make_user, make_citizen, auth):
    r = make_user(Role.RESEARCHER)
    syn, real = make_citizen(synthetic=True), make_citizen(synthetic=False)
    h = auth(r)
    assert client.get(f"/api/citizens/{syn.id}/states", headers=h).status_code == 200
    assert client.get(f"/api/citizens/{real.id}/states", headers=h).status_code == 404
    assert {c["id"] for c in client.get("/api/citizens", headers=h).json()} == {str(syn.id)}


def test_admin_sees_all(client, make_user, make_citizen, auth):
    a = make_user(Role.ADMIN)
    syn, real = make_citizen(synthetic=True), make_citizen(synthetic=False)
    h = auth(a)
    assert {c["id"] for c in client.get("/api/citizens", headers=h).json()} == {str(syn.id), str(real.id)}


def test_citizen_without_profile_gets_404(client, make_user, auth):
    assert client.get("/api/citizens/me", headers=auth(make_user())).status_code == 404


def test_invalid_uuid_is_422(client, make_user, auth):
    assert client.get("/api/citizens/not-a-uuid", headers=auth(make_user())).status_code == 422
