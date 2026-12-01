from sqlalchemy.dialects import postgresql

from app.services.dependency_service import SchemeScope, _scheme_query


def test_selected_cohort_scope_compiles_to_jsonb_membership_filter():
    statement = _scheme_query(SchemeScope(selected_cohort_only=True))
    compiled = statement.compile(dialect=postgresql.dialect())
    assert "schemes.tags @>" in str(compiled)
    assert ["research_cohort_50"] in compiled.params.values()


def test_unscoped_query_does_not_apply_selected_cohort_filter():
    statement = _scheme_query(SchemeScope())
    compiled = statement.compile(dialect=postgresql.dialect())
    assert "schemes.tags @>" not in str(compiled)
