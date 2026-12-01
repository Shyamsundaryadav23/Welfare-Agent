from app.services.dependency_service import SchemeScope
from app.services.temporal_pipeline import resolve_transition_scope


def test_non_demo_temporal_runs_default_to_selected_50_scope():
    assert resolve_transition_scope(None, demo_mode=False) == SchemeScope(selected_cohort_only=True)


def test_demo_mode_keeps_synthetic_fixture_scope_unrestricted():
    assert resolve_transition_scope(None, demo_mode=True) is None


def test_explicit_scope_is_never_overridden():
    explicit = SchemeScope(data_origins=frozenset(), selected_cohort_only=False)
    assert resolve_transition_scope(explicit, demo_mode=False) is explicit
