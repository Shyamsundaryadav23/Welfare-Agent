import csv
import json
from pathlib import Path

import pytest

from app.services import csv_pipeline as p

RAW_HEADER = ["scheme_name", "slug", "details", "benefits", "eligibility", "application", "documents",
              "level", "schemeCategory", "", "tags"]


def _raw(path: Path, rows: list[dict]) -> Path:
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=RAW_HEADER)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in RAW_HEADER})
    return path


def _row(slug="s1", **kw):
    base = dict(scheme_name="Scheme " + slug, slug=slug, details="d", benefits="b", eligibility="Must be 60+",
                application="a", documents="x", level="Central", schemeCategory="Agriculture, Banking", tags="A, B")
    return {**base, **kw}


def test_build_marks_everything_candidate_and_cleans(tmp_path):
    raw = _raw(tmp_path / "raw.csv", [
        _row("s1", benefits="\ufeffMoney\u200b"),
        _row("s1", benefits="\ufeffMoney\u200b"),              # exact duplicate -> dropped
        _row("s2", level="State", schemeCategory="Women and Child"),
    ])
    rep = p.build_candidates(raw, tmp_path / "out")
    assert rep["schemes_written"] == 2 and rep["dropped_duplicate_rows"] == 1
    data = p.read_dataset(tmp_path / "out")
    s1 = next(r for r in data["schemes.csv"] if r["slug"] == "s1")
    assert s1["review_status"] == "candidate" and s1["benefits"] == "Money"
    assert s1["category"] == "Agriculture" and s1["categories"] == "Agriculture|Banking"
    assert s1["state"] == ""                                     # never guessed
    assert data["eligibility_rules.csv"] == [] and data["dependencies.csv"] == [] and data["rule_versions.csv"] == []  # never fabricated
    assert all(r["verification_status"] == "candidate" for r in data["sources.csv"])
    assert p.validate_dataset(tmp_path / "out").ok


def test_conflicting_duplicate_slugs_are_surfaced_not_merged(tmp_path):
    raw = _raw(tmp_path / "raw.csv", [_row("s1"), _row("s1", benefits="DIFFERENT")])
    with pytest.raises(ValueError, match="DIFFERENT content"):
        p.build_candidates(raw, tmp_path / "out")


def test_missing_raw_columns_rejected(tmp_path):
    bad = tmp_path / "raw.csv"
    bad.write_text("scheme_name,slug\nx,y\n")
    with pytest.raises(ValueError, match="missing columns"):
        p.build_candidates(bad, tmp_path / "out")


@pytest.fixture
def dataset(tmp_path):
    raw = _raw(tmp_path / "raw.csv", [_row("s1"), _row("s2", level="State")])
    p.build_candidates(raw, tmp_path / "d")
    return tmp_path / "d"


def _append(directory: Path, name: str, row: dict):
    with (directory / name).open("a", newline="", encoding="utf-8") as fh:
        csv.DictWriter(fh, fieldnames=p.FILES[name]).writerow(row)


def _add_rule(directory: Path, code="MYS-s1", version="1", status="candidate", op="AND", conds=None, extra_groups=(),
              cond_status=None):
    """Append one rule version: root group g0 (operator `op`) holding the given conditions."""
    _append(directory, "rule_versions.csv", dict(scheme_code=code, rule_version=version, rule_status=status,
                                                 effective_from="", effective_to=""))
    _append(directory, "rule_groups.csv", dict(scheme_code=code, rule_version=version, group_id="g0",
                                               parent_group_id="", operator=op, ordinal="0", label=""))
    for g in extra_groups:
        _append(directory, "rule_groups.csv", dict(scheme_code=code, rule_version=version, label="", **g))
    for i, c in enumerate(conds or [dict()]):
        base = dict(scheme_code=code, rule_version=version, group_id="g0", ordinal=str(i), attribute="age",
                    operator="gte", value_type="number", value_json="60", unit="years", valid_from="", valid_to="",
                    condition_status=cond_status or status, condition_description="", source_url="")
        _append(directory, "eligibility_rules.csv", {**base, **c})


def _errors(d):
    return "\n".join(p.validate_dataset(d).errors)


def test_validator_accepts_good_rule(dataset):
    _add_rule(dataset)
    assert p.validate_dataset(dataset).ok


def test_validator_accepts_nested_groups(dataset):
    _add_rule(dataset, conds=[
        dict(group_id="g0", ordinal="0"),
        dict(group_id="g1", ordinal="0", attribute="is_student", operator="eq", value_type="boolean", value_json="true", unit=""),
        dict(group_id="g1", ordinal="1", attribute="employment_status", operator="eq", value_type="string",
             value_json='"unemployed"', unit=""),
        dict(group_id="g2", ordinal="0", attribute="owns_agricultural_land", operator="eq", value_type="boolean",
             value_json="true", unit="")],
        extra_groups=[dict(group_id="g1", parent_group_id="g0", operator="OR", ordinal="1"),
                      dict(group_id="g2", parent_group_id="g0", operator="NOT", ordinal="2")])
    assert p.validate_dataset(dataset).ok, _errors(dataset)


@pytest.mark.parametrize("override,expected", [
    ({"attribute": "shoe_size"}, "UNKNOWN_ATTRIBUTE"),
    ({"operator": "approximately"}, "invalid operator"),
    ({"value_json": "not json"}, "not valid JSON"),
    ({"operator": "between", "value_type": "number_range", "value_json": "[1]"}, "INVALID_OPERAND"),
    ({"operator": "in", "value_type": "number_list", "value_json": "5"}, "INVALID_OPERAND"),
    ({"operator": "gt", "value_type": "string", "value_json": '"abc"'}, "INVALID_OPERAND"),
    ({"operator": "contains"}, "UNSUPPORTED_OPERATOR"),               # contains on a number attribute
    ({"unit": ""}, "UNIT_MISMATCH"),
    ({"value_type": "string", "value_json": '"x"', "operator": "eq"}, "RULE_TYPE_MISMATCH"),
    ({"group_id": "nope"}, "not defined in rule_groups.csv"),
    ({"scheme_code": "MYS-nope"}, "no rule_versions row"),
])
def test_validator_rejects_bad_conditions(dataset, override, expected):
    _add_rule(dataset, conds=[override])
    assert expected in _errors(dataset)


def test_validator_rejects_bad_group_structure(dataset):
    _add_rule(dataset, op="NOT", conds=[dict(ordinal="0"), dict(ordinal="1", attribute="household_size", value_json="2", unit="persons")])
    assert "NOT must have exactly one child" in _errors(dataset)


def test_validator_rejects_orphan_group_and_missing_root(dataset):
    _add_rule(dataset, extra_groups=[dict(group_id="g9", parent_group_id="missing", operator="AND", ordinal="3")])
    assert "g9" in _errors(dataset) or "missing" in _errors(dataset)


def test_approved_rule_needs_source_dependency_and_approved_conditions(dataset):
    _add_rule(dataset, status="approved")
    errs = _errors(dataset)
    assert "no verified source" in errs and "no approved dependency record" in errs


def test_validator_blocks_approval_without_verified_source(dataset):
    text = (dataset / "schemes.csv").read_text().replace(",candidate\n", ",approved\n", 1)
    (dataset / "schemes.csv").write_text(text)
    assert "has no verified source" in _errors(dataset)


def test_validator_blocks_synthetic_in_research_data(dataset):
    text = (dataset / "schemes.csv").read_text().replace("myscheme_import", "synthetic_fixture", 1)
    (dataset / "schemes.csv").write_text(text)
    assert "synthetic fixture in the research dataset" in _errors(dataset)
    assert p.validate_dataset(dataset, allow_synthetic=True).ok


def test_validator_dependency_rules(dataset):
    def dep(**kw):
        return {**dict(scheme_code="MYS-s1", dependency_type="prerequisite", attribute="",
                       depends_on_scheme_code="MYS-s2", status="candidate", note=""), **kw}
    _append(dataset, "dependencies.csv", dep())
    _append(dataset, "dependencies.csv", dep(scheme_code="MYS-s2", depends_on_scheme_code="MYS-s1"))
    assert "prerequisite cycle" in _errors(dataset)
    _append(dataset, "dependencies.csv", dep(depends_on_scheme_code="MYS-s1"))
    assert "cannot depend on itself" in _errors(dataset)
    _append(dataset, "dependencies.csv", dep(depends_on_scheme_code="", attribute=""))
    assert "needs an attribute" in _errors(dataset)


def test_header_mismatch_detected(dataset):
    (dataset / "dependencies.csv").write_text("a,b\n")
    assert "header mismatch" in _errors(dataset)


def test_import_is_idempotent_and_preserves_review_state(dataset, db, make_user):
    from sqlalchemy import select
    from app.core.enums import ReviewStatus
    from app.models import Scheme, SchemeSource

    _add_rule(dataset)
    first = p.import_dataset(db, dataset)
    assert first["schemes_created"] == 2 and first["rule_versions_created"] == 1
    # a reviewer promotes a scheme; re-importing the CSV must not silently revert that
    s = db.scalar(select(Scheme).where(Scheme.scheme_code == "MYS-s1"))
    s.review_status = ReviewStatus.PENDING_REVIEW
    db.commit()
    second = p.import_dataset(db, dataset)
    assert second.get("schemes_created", 0) == 0 and second["rule_versions_skipped_existing"] == 1
    db.expire_all()
    assert db.scalar(select(Scheme).where(Scheme.scheme_code == "MYS-s1")).review_status == ReviewStatus.PENDING_REVIEW
    assert db.query(Scheme).count() == 2 and db.query(SchemeSource).count() == 2


def test_demo_fixtures_are_valid_and_labelled(tmp_path):
    from app.services.demo_fixtures import write_demo_fixtures
    write_demo_fixtures(tmp_path)
    assert p.validate_dataset(tmp_path, allow_synthetic=True).ok
    assert not p.validate_dataset(tmp_path, allow_synthetic=False).ok
    data = p.read_dataset(tmp_path)
    assert all(r["name"].startswith("[SYNTHETIC]") and r["data_origin"] == "synthetic_fixture"
               for r in data["schemes.csv"])
