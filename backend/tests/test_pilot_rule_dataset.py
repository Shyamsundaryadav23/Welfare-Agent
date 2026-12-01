from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from app.core.enums import EligibilityResult, ReviewStatus
from app.engine.evaluator import evaluate_scheme
from app.services.csv_pipeline import build_rule_specs, read_dataset, validate_dataset

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "processed"


def pilot_specs():
    data = read_dataset(DATA)
    sources = {(s["scheme_code"], s["url"]): s for s in data["sources.csv"]}
    specs, errors = build_rule_specs(data, sources)
    assert not errors
    return specs


def test_pilot_dataset_is_valid_and_only_three_schemes_have_candidate_rules():
    report = validate_dataset(DATA)
    assert report.ok, report.errors
    assert report.counts["rule_versions"] == 4
    assert report.counts["rule_conditions"] == 11
    assert {c for c, _ in pilot_specs()} == {"MYS-pmjjby", "MYS-pmsby", "MYS-apy"}


def test_pmjjby_candidate_rule_has_correct_inclusive_age_boundaries():
    rule = pilot_specs()[("MYS-pmjjby", "1")]
    as_of = datetime(2026, 11, 1, tzinfo=timezone.utc)
    for age, expected in [(17, EligibilityResult.NOT_ELIGIBLE), (18, EligibilityResult.ELIGIBLE),
                          (50, EligibilityResult.ELIGIBLE), (51, EligibilityResult.NOT_ELIGIBLE)]:
        result = evaluate_scheme("MYS-pmjjby", [rule], {
            "age": age, "has_participating_bank_or_post_office_account": True
        }, as_of=as_of)
        # Rule is deliberately unapproved, so public status remains UNKNOWN;
        # provisional_status exposes deterministic logic for the test harness.
        assert result.status is EligibilityResult.UNKNOWN
        assert result.provisional_status is expected
        assert result.authoritative is False


def test_apy_selects_policy_version_around_2022_tax_rule_start_date():
    rules = [pilot_specs()[("MYS-apy", "1")], pilot_specs()[("MYS-apy", "2")]]
    before = datetime(2022, 9, 30, 23, 59, tzinfo=timezone.utc)
    after = datetime(2022, 10, 1, 0, 0, tzinfo=timezone.utc)
    attrs = {"age": 30, "is_indian_citizen": True,
             "has_savings_bank_or_post_office_savings_account": True,
             "is_or_has_been_income_tax_payer": True}
    r1 = evaluate_scheme("MYS-apy", rules, attrs, as_of=before)
    r2 = evaluate_scheme("MYS-apy", rules, attrs, as_of=after)
    assert r1.rule_version == 1
    assert r1.provisional_status is EligibilityResult.ELIGIBLE
    assert r2.rule_version == 2
    assert r2.provisional_status is EligibilityResult.NOT_ELIGIBLE
    assert r1.status is r2.status is EligibilityResult.UNKNOWN  # approval gate is intentional


def test_pmsby_candidate_rule_has_inclusive_joining_age_boundaries():
    rule = pilot_specs()[("MYS-pmsby", "1")]
    as_of = datetime(2026, 11, 1, tzinfo=timezone.utc)
    for age, expected in [(17, EligibilityResult.NOT_ELIGIBLE), (18, EligibilityResult.ELIGIBLE),
                          (70, EligibilityResult.ELIGIBLE), (71, EligibilityResult.NOT_ELIGIBLE)]:
        result = evaluate_scheme("MYS-pmsby", [rule], {
            "age": age, "has_participating_bank_or_post_office_account": True
        }, as_of=as_of)
        assert result.status is EligibilityResult.UNKNOWN
        assert result.provisional_status is expected
        assert not result.authoritative


def test_apy_tax_exclusion_is_applied_only_to_new_applications_after_cutoff():
    rules = [pilot_specs()[("MYS-apy", "1")], pilot_specs()[("MYS-apy", "2")]]
    before = datetime(2022, 9, 30, 23, 59, tzinfo=timezone.utc)
    after = datetime(2022, 10, 1, 0, 0, tzinfo=timezone.utc)
    taxpayer = {"age": 30, "is_indian_citizen": True,
                "has_savings_bank_or_post_office_savings_account": True,
                "is_or_has_been_income_tax_payer": True}
    non_taxpayer = {**taxpayer, "is_or_has_been_income_tax_payer": False}
    assert evaluate_scheme("MYS-apy", rules, taxpayer, as_of=before).provisional_status is EligibilityResult.ELIGIBLE
    assert evaluate_scheme("MYS-apy", rules, taxpayer, as_of=after).provisional_status is EligibilityResult.NOT_ELIGIBLE
    assert evaluate_scheme("MYS-apy", rules, non_taxpayer, as_of=after).provisional_status is EligibilityResult.ELIGIBLE


def test_apy_missing_required_citizen_fact_remains_unknown():
    rules = [pilot_specs()[("MYS-apy", "1")], pilot_specs()[("MYS-apy", "2")]]
    after = datetime(2026, 11, 1, tzinfo=timezone.utc)
    result = evaluate_scheme("MYS-apy", rules, {"age": 30, "is_indian_citizen": True}, as_of=after)
    assert result.status is EligibilityResult.UNKNOWN
    assert result.provisional_status is EligibilityResult.UNKNOWN
    assert any(item["code"] == "MISSING_VALUE" and
               item.get("attribute") == "has_savings_bank_or_post_office_savings_account"
               for item in result.reason_codes)


def test_candidate_pilot_sources_do_not_misrepresent_paraphrases_as_exact_evidence():
    data = read_dataset(DATA)
    pilot_codes = {"MYS-pmjjby", "MYS-pmsby", "MYS-apy"}
    pilot_sources = [row for row in data["sources.csv"]
                     if row["scheme_code"] in pilot_codes and row["source_type"] == "central_official"]
    assert len(pilot_sources) == 3
    assert all(row["verification_status"] == "candidate" for row in pilot_sources)
    assert all(not (row["supporting_passage"] or "").strip() for row in pilot_sources)
