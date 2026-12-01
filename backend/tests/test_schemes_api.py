from app.core.enums import DataOrigin, ReviewStatus, Role, SourceType


def _src(db, scheme, status=ReviewStatus.CANDIDATE):
    from app.models import SchemeSource
    s = SchemeSource(scheme_id=scheme.id, url=f"https://example.com/{scheme.scheme_code}",
                     source_type=SourceType.OTHER, verification_status=status, supporting_passage="p")
    db.add(s)
    db.commit()
    return s


def test_list_requires_auth_and_paginates(client, make_user, make_scheme, auth):
    for i in range(25):
        make_scheme(name=f"Scheme {i:02d}")
    h = auth(make_user())
    r = client.get("/api/schemes?page_size=10&page=3", headers=h).json()
    assert r["total"] == 25 and len(r["items"]) == 5 and r["page"] == 3
    assert client.get("/api/schemes?page_size=1000", headers=h).status_code == 422


def test_search_filters_and_wildcard_escaping(client, make_user, make_scheme, auth):
    make_scheme(code="A", name="Rural 100% Housing", categories=("Housing & Shelter",))
    make_scheme(code="B", name="Rural Housing Plain", categories=("Housing & Shelter",))
    make_scheme(code="C", name="Student Aid", categories=("Education & Learning",), tags=("scholarship",))
    h = auth(make_user())
    names = lambda q: sorted(i["scheme_code"] for i in client.get(f"/api/schemes?{q}", headers=h).json()["items"])
    assert names("q=100%25") == ["A"]                 # '%' is literal, not a wildcard
    assert names("q=%25") == ["A"]
    assert names("q=_") == []                         # '_' is literal too
    assert names("q=scholar") == ["C"]                # tag search
    assert names("category=Housing%20%26%20Shelter") == ["A", "B"]
    assert names("level=central") == []
    assert names("review_status=approved") == []
    assert client.get("/api/schemes?level=bogus", headers=h).status_code == 422


def test_sql_injection_attempt_is_inert(client, make_user, make_scheme, auth):
    make_scheme(code="A")
    h = auth(make_user())
    r = client.get("/api/schemes", params={"q": "'; DROP TABLE schemes; --"}, headers=h)
    assert r.status_code == 200 and r.json()["total"] == 0
    assert client.get("/api/schemes", headers=h).json()["total"] == 1


def test_synthetic_hidden_unless_requested(client, make_user, make_scheme, auth):
    make_scheme(code="REAL")
    make_scheme(code="FAKE", origin=DataOrigin.SYNTHETIC_FIXTURE)
    h = auth(make_user())
    assert [i["scheme_code"] for i in client.get("/api/schemes", headers=h).json()["items"]] == ["REAL"]
    r = client.get("/api/schemes?data_origin=synthetic_fixture", headers=h).json()
    assert [i["scheme_code"] for i in r["items"]] == ["FAKE"]


def test_detail_and_404(client, make_user, make_scheme, auth, db):
    s = make_scheme(code="X1", name="X One")
    _src(db, s)
    h = auth(make_user())
    d = client.get("/api/schemes/X1", headers=h).json()
    assert d["name"] == "X One" and len(d["sources"]) == 1 and d["rules"] == []
    assert client.get("/api/schemes/NOPE", headers=h).status_code == 404


def test_stats(client, make_user, make_scheme, auth):
    make_scheme(code="A")
    make_scheme(code="B", status=ReviewStatus.VERIFIED)
    s = client.get("/api/schemes/stats", headers=auth(make_user())).json()
    assert s["total"] == 2 and s["by_review_status"] == {"candidate": 1, "verified": 1}
    assert s["structured_rule_count"] == 0


def test_review_status_permissions(client, make_user, make_scheme, auth):
    make_scheme(code="S1")
    citizen = make_user(Role.CITIZEN)
    body = {"status": "pending_review"}
    assert client.patch("/api/schemes/S1/review-status", json=body, headers=auth(citizen)).status_code == 403
    r = client.patch("/api/schemes/S1/review-status", json=body, headers=auth(make_user(Role.RESEARCHER)))
    assert r.status_code == 200 and r.json()["review_status"] == "pending_review"


def test_approval_needs_admin_and_verified_source(client, make_user, make_scheme, auth, db):
    s = make_scheme(code="S2")
    researcher, admin = make_user(Role.RESEARCHER), make_user(Role.ADMIN)
    approve = {"status": "approved"}
    assert client.patch("/api/schemes/S2/review-status", json=approve, headers=auth(researcher)).status_code == 403
    # admin, but only a candidate source -> refused
    src = _src(db, s)
    r = client.patch("/api/schemes/S2/review-status", json=approve, headers=auth(admin))
    assert r.status_code == 409 and "verified source" in r.json()["detail"]
    # researcher verifies the source, admin may now approve
    v = client.patch(f"/api/schemes/sources/{src.id}", json={"verification_status": "verified"},
                     headers=auth(researcher))
    assert v.status_code == 200
    assert client.patch(f"/api/schemes/sources/{src.id}", json={"verification_status": "approved"},
                        headers=auth(researcher)).status_code == 403
    assert client.patch("/api/schemes/S2/review-status", json=approve, headers=auth(admin)).status_code == 200


def test_selected_cohort_filter_is_researcher_admin_only(client, make_user, make_scheme, auth):
    make_scheme(code="SELECTED", tags=("research_cohort_50", "research_selection_S01"))
    make_scheme(code="OTHER", tags=("scholarship",))
    citizen_h = auth(make_user(Role.CITIZEN))
    all_rows = client.get("/api/schemes", headers=citizen_h).json()
    assert all_rows["total"] == 2
    assert client.get("/api/schemes?selected_cohort_50=true", headers=citizen_h).status_code == 403
    researcher_h = auth(make_user(Role.RESEARCHER))
    selected = client.get("/api/schemes?selected_cohort_50=true", headers=researcher_h).json()
    assert selected["total"] == 1
    assert selected["items"][0]["scheme_code"] == "SELECTED"


def test_rule_approval_atomically_approves_conditions_and_dependencies(client, make_user, make_scheme, auth, db):
    from app.core.enums import DependencyType, GroupOperator, Operator, ValueType
    from app.models import EligibilityRule, RuleCondition, RuleGroup, SchemeDependency

    scheme = make_scheme(code="PILOT-RULE", status=ReviewStatus.VERIFIED)
    source = _src(db, scheme, ReviewStatus.VERIFIED)
    rule = EligibilityRule(scheme_id=scheme.id, version=1, status=ReviewStatus.CANDIDATE)
    db.add(rule)
    db.flush()
    group = RuleGroup(rule_id=rule.id, parent_group_id=None, operator=GroupOperator.AND, ordinal=0)
    db.add(group)
    db.flush()
    db.add(RuleCondition(rule_id=rule.id, group_id=group.id, ordinal=0, attribute="age",
                         operator=Operator.BETWEEN, value=[18, 50], value_type=ValueType.NUMBER_RANGE,
                         unit="years", status=ReviewStatus.CANDIDATE, source_id=source.id,
                         description="Applicant age falls in the documented range"))
    dep = SchemeDependency(scheme_id=scheme.id, dependency_type=DependencyType.RULE_INPUT,
                           attribute="age", status=ReviewStatus.CANDIDATE)
    db.add(dep)
    db.commit()

    researcher, admin = make_user(Role.RESEARCHER), make_user(Role.ADMIN)
    path = "/api/schemes/PILOT-RULE/rules/1/review-status"
    body = {"status": "approved"}
    assert client.patch(path, json=body, headers=auth(researcher)).status_code == 403
    response = client.patch(path, json=body, headers=auth(admin))
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "approved"
    db.refresh(rule)
    db.refresh(dep)
    assert rule.status is ReviewStatus.APPROVED
    assert all(c.status is ReviewStatus.APPROVED for c in rule.conditions)
    assert dep.status is ReviewStatus.APPROVED


def test_rule_approval_refuses_unverified_source(client, make_user, make_scheme, auth, db):
    from app.core.enums import DependencyType, GroupOperator, Operator, ValueType
    from app.models import EligibilityRule, RuleCondition, RuleGroup, SchemeDependency

    scheme = make_scheme(code="PILOT-RULE-UNVERIFIED", status=ReviewStatus.VERIFIED)
    source = _src(db, scheme, ReviewStatus.CANDIDATE)
    rule = EligibilityRule(scheme_id=scheme.id, version=1, status=ReviewStatus.CANDIDATE)
    db.add(rule)
    db.flush()
    group = RuleGroup(rule_id=rule.id, parent_group_id=None, operator=GroupOperator.AND, ordinal=0)
    db.add(group)
    db.flush()
    db.add(RuleCondition(rule_id=rule.id, group_id=group.id, ordinal=0, attribute="age",
                         operator=Operator.BETWEEN, value=[18, 50], value_type=ValueType.NUMBER_RANGE,
                         unit="years", status=ReviewStatus.CANDIDATE, source_id=source.id))
    db.add(SchemeDependency(scheme_id=scheme.id, dependency_type=DependencyType.RULE_INPUT,
                            attribute="age", status=ReviewStatus.CANDIDATE))
    db.commit()
    admin = make_user(Role.ADMIN)
    response = client.patch("/api/schemes/PILOT-RULE-UNVERIFIED/rules/1/review-status",
                            json={"status": "approved"}, headers=auth(admin))
    assert response.status_code == 409
    assert "verified source" in response.json()["detail"]
