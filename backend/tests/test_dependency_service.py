import pytest
from sqlalchemy import select

from app.core.enums import DataOrigin, DependencyType, ReviewStatus
from app.models import Scheme, SchemeDependency
from app.services import dependency_service as ds


def codes(aff):
    return [s.scheme_code for s in aff.schemes]


def test_dependencies_of_an_attribute(db, demo):
    got = ds.get_dependencies(db, "annual_household_income")
    assert [d.scheme_code for d in got] == ["SYN-INCOME-SUPPORT", "SYN-SENIOR-ALLOWANCE", "SYN-STUDENT-STIPEND", "SYN-UNVERIFIED-SCHEME"]
    assert all(d.status == "approved" and d.attribute == "annual_household_income" for d in got)
    assert ds.get_dependencies(db, "shoe_size") == []


def test_affected_schemes_for_one_attribute(db, demo):
    aff = ds.get_affected_schemes(db, ["annual_household_income"])
    assert codes(aff) == ["SYN-INCOME-SUPPORT", "SYN-SENIOR-ALLOWANCE", "SYN-STUDENT-STIPEND", "SYN-UNVERIFIED-SCHEME"]


def test_multiple_attributes_give_deduplicated_union(db, demo):
    aff = ds.get_affected_schemes(db, ["annual_household_income", "age", "age"])      # repeated attribute too
    assert codes(aff) == sorted(set(codes(aff)))                                       # no duplicates, sorted
    assert set(codes(aff)) == {"SYN-INCOME-SUPPORT", "SYN-SENIOR-ALLOWANCE", "SYN-STUDENT-STIPEND", "SYN-UNVERIFIED-SCHEME",
                               "SYN-LIVELIHOOD-GRANT"}
    both = next(s for s in aff.schemes if s.scheme_code == "SYN-SENIOR-ALLOWANCE")
    assert sorted(t["attribute"] for t in both.triggers) == ["age", "annual_household_income"]   # one entry, two triggers
    union = set(codes(ds.get_affected_schemes(db, ["age"]))) | set(codes(ds.get_affected_schemes(db, ["annual_household_income"])))
    assert set(codes(aff)) == union


def test_no_attributes_or_unreferenced_attribute_selects_nothing(db, demo):
    assert ds.get_affected_schemes(db, []).schemes == []
    assert ds.get_affected_schemes(db, ["marital_status"]).schemes == []


def test_only_approved_dependency_records_are_used(db, demo):
    s = demo["SYN-SENIOR-ALLOWANCE"]
    dep = db.scalar(select(SchemeDependency).where(SchemeDependency.scheme_id == s.id, SchemeDependency.attribute == "age"))
    dep.status = ReviewStatus.CANDIDATE
    db.commit()
    assert "SYN-SENIOR-ALLOWANCE" not in codes(ds.get_affected_schemes(db, ["age"]))
    assert "SYN-SENIOR-ALLOWANCE" in [d.scheme_code for d in ds.get_dependencies(db, "age", include_unapproved=True)]
    cov = ds.coverage_report(db)
    assert cov.unapproved_dependency_records == 1 and "SYN-SENIOR-ALLOWANCE" in cov.incomplete       # approved rule lost its dependency


def test_selection_is_not_keyword_based(db, demo):
    """A scheme whose *name/text* mentions income but has no dependency record is NOT selected."""
    db.add(Scheme(scheme_code="X-INCOME", slug="x", name="Annual household income relief", government_level="state",
                  category="c", categories=["c"], applicability="a", data_origin=DataOrigin.MANUAL,
                  review_status=ReviewStatus.APPROVED, eligibility_text="annual_household_income <= 1"))
    db.commit()
    assert "X-INCOME" not in codes(ds.get_affected_schemes(db, ["annual_household_income"]))


def test_attribute_to_scheme_prerequisite_records_are_not_attribute_selection(db, demo):
    assert db.scalar(select(SchemeDependency).where(SchemeDependency.dependency_type == DependencyType.PREREQUISITE)) is not None
    assert "SYN-ADVANCED-STUDY" not in codes(ds.get_affected_schemes(db, ["annual_household_income"]))


# --- coverage / honesty about incompleteness ----------------------------------------------------------------------------
def test_coverage_is_not_exhaustive_when_schemes_lack_approved_rules(db, demo):
    cov = ds.coverage_report(db)
    assert cov.total_schemes == 7 and "SYN-UNVERIFIED-SCHEME" in cov.no_approved_rule and not cov.exhaustive
    assert any("NOT exhaustive" in d for d in cov.disclosures)
    aff = ds.get_affected_schemes(db, ["age"])
    assert aff.exhaustive is False and aff.to_dict()["coverage"]["no_approved_rule_count"] == 1


def test_coverage_exhaustive_only_when_every_scheme_in_scope_is_fully_covered(db, demo):
    approved = ds.SchemeScope(frozenset({DataOrigin.SYNTHETIC_FIXTURE}))
    unver = demo["SYN-UNVERIFIED-SCHEME"]
    db.delete(unver)             # remove the one unassessable scheme
    db.commit()
    cov = ds.coverage_report(db, approved)
    assert cov.exhaustive and cov.no_approved_rule == [] and cov.incomplete == {}
    assert any("complete approved dependency" in d for d in cov.disclosures)


def test_catalogue_candidates_make_the_list_non_exhaustive(db, demo, make_scheme):
    for i in range(5):
        make_scheme(code=f"CAND-{i}")
    cov = ds.coverage_report(db)
    assert len(cov.no_approved_rule) == 6 and not cov.exhaustive
    assert {f"CAND-{i}" for i in range(5)} <= set(cov.no_approved_rule)
    assert any(d.startswith("6 of 12") for d in cov.disclosures)


def test_scope_limits_the_universe(db, demo, make_scheme):
    make_scheme(code="CAND-1")
    syn = ds.SchemeScope(frozenset({DataOrigin.SYNTHETIC_FIXTURE}))
    assert ds.coverage_report(db, syn).total_schemes == 7
    assert "CAND-1" not in ds.coverage_report(db, syn).no_approved_rule


def test_unaffected_partition_distinguishes_proof_from_ignorance(db, demo, make_scheme):
    make_scheme(code="CAND-1")
    u = ds.get_unaffected_schemes(db, ["annual_household_income"])
    assert "SYN-ADVANCED-STUDY" in u["provably_unaffected"] and "SYN-RURAL-HOUSING" in u["provably_unaffected"]
    assert "CAND-1" in u["unassessable_no_approved_rule"] and "CAND-1" not in u["provably_unaffected"]
    assert u["exhaustive"] is False
    assert not set(u["provably_unaffected"]) & {"SYN-INCOME-SUPPORT", "SYN-SENIOR-ALLOWANCE"}


def test_explain_selection_is_auditable(db, demo):
    exp = ds.explain_scheme_selection(db, ["annual_household_income"])
    assert exp["selection_method"] == "approved scheme_dependencies records only" and exp["exhaustive"] is False
    item = next(i for i in exp["selected"] if i["scheme_code"] == "SYN-INCOME-SUPPORT")
    assert item["triggers"][0]["attribute"] == "annual_household_income" and item["triggers"][0]["dependency_id"]
    use = item["rule_conditions_using_attributes"][0]
    assert (use["operator"], use["expected"], use["rule_version"], use["rule_status"]) == ("lte", 300000, 1, "approved")
    assert "SYN-INCOME-SUPPORT" in item["explanation"] and item["triggers"][0]["dependency_id"] in item["explanation"]
