"""Synthetic demo fixtures. Every record is fictional and flagged data_origin=synthetic_fixture.

Thresholds below are INVENTED for software testing. They are not real government criteria.
"""
import json
from pathlib import Path

from app.services.csv_pipeline import (
    DEP_COLS, RULE_COLS, RULE_GROUP_COLS, RULE_VERSION_COLS, SCHEME_COLS, SOURCE_COLS, _write,
)

PASSAGE = "SYNTHETIC FIXTURE: fictional rule invented for software testing; not a real scheme or criterion."
INR, YRS = "INR/year", "years"


def C(attr, op, value, vtype, unit="", desc=""):
    return ("cond", attr, op, value, vtype, unit, desc)


def G(op, *children, label=""):
    return ("group", op, list(children), label)


# (code, name, level, category, review_status/rule_status, tree)
_SCHEMES = [
    ("SYN-SENIOR-ALLOWANCE", "[SYNTHETIC] Demo Senior Citizen Allowance", "central", "Social welfare & Empowerment", "approved",
     G("AND", C("age", "gte", 60, "number", YRS, "Age is at least 60 (fictional)"),
       C("annual_household_income", "lte", 200000, "number", INR, "Income at most ₹2,00,000 (fictional)"))),
    ("SYN-STUDENT-STIPEND", "[SYNTHETIC] Demo Student Stipend", "state", "Education & Learning", "approved",
     G("AND", C("is_student", "eq", True, "boolean", "", "Currently a student (fictional)"),
       C("age", "between", [17, 25], "number_range", YRS, "Age between 17 and 25 (fictional)"),
       C("annual_household_income", "lte", 300000, "number", INR, "Income at most ₹3,00,000 (fictional)"))),
    ("SYN-ADVANCED-STUDY", "[SYNTHETIC] Demo Advanced Study Grant", "state", "Education & Learning", "approved",
     G("AND", C("education_level", "in", ["graduate", "postgraduate"], "string_list", "", "Graduate or above (fictional)"),
       C("is_student", "eq", True, "boolean", "", "Currently a student (fictional)"))),
    ("SYN-RURAL-HOUSING", "[SYNTHETIC] Demo Rural Housing Grant", "central", "Housing & Shelter", "approved",
     G("AND", C("residence_type", "eq", "rural", "string", "", "Rural resident (fictional)"),
       C("has_bpl_card", "eq", True, "boolean", "", "Holds a BPL card (fictional)"),
       G("NOT", C("receiving_schemes", "contains", "SYN-RURAL-HOUSING", "string", "", "Already receiving this grant (fictional)"),
         label="not already a recipient"))),
    # The controlled example from the specification: income threshold 3,00,000 plus an adult-age condition.
    ("SYN-INCOME-SUPPORT", "[SYNTHETIC] Demo Income Support", "central", "Social welfare & Empowerment", "approved",
     G("AND", C("annual_household_income", "lte", 300000, "number", INR, "Income at most ₹3,00,000 (fictional)"),
       C("age", "gte", 18, "number", YRS, "Adult (fictional)"))),
    # Nested alternatives: age AND (unemployed OR student) AND NOT land-owner.
    ("SYN-LIVELIHOOD-GRANT", "[SYNTHETIC] Demo Livelihood Grant", "state", "Skills & Employment", "approved",
     G("AND", C("age", "between", [18, 40], "number_range", YRS, "Age 18-40 (fictional)"),
       G("OR", C("employment_status", "eq", "unemployed", "string", "", "Unemployed (fictional)"),
         C("is_student", "eq", True, "boolean", "", "Student (fictional)"), label="either pathway"),
       G("NOT", C("owns_agricultural_land", "eq", True, "boolean", "", "Owns agricultural land (fictional)"),
         label="no agricultural land"))),
    # Deliberately UNAPPROVED rule: results must stay UNKNOWN (provisional only).
    ("SYN-UNVERIFIED-SCHEME", "[SYNTHETIC] Demo Unverified Scheme", "state", "Social welfare & Empowerment", "candidate",
     G("AND", C("annual_household_income", "lte", 250000, "number", INR, "Income at most ₹2,50,000 (fictional, UNVERIFIED)"))),
]
_DEPENDENCIES = [
    ("SYN-ADVANCED-STUDY", "prerequisite", "", "SYN-STUDENT-STIPEND", "approved", "Fictional: requires stipend first"),
]


def _flatten(code, tree):
    groups, conds, counter = [], [], [0]

    def walk(node, parent, ordinal):
        if node[0] == "cond":
            conds.append((parent, ordinal, node))
            return
        gid = f"g{counter[0]}"
        counter[0] += 1
        groups.append({"group_id": gid, "parent_group_id": parent or "", "operator": node[1], "ordinal": ordinal,
                       "label": node[3]})
        for i, ch in enumerate(node[2]):
            walk(ch, gid, i)

    walk(tree, None, 0)
    return groups, conds


def write_demo_fixtures(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    schemes, sources, versions, groups_out, conds_out, deps = [], [], [], [], [], []
    for code, name, level, cat, status, tree in _SCHEMES:
        url = f"synthetic://fixture/{code.lower()}"
        schemes.append({
            "scheme_code": code, "slug": code.lower(), "name": name, "government_level": level, "state": "",
            "category": cat, "categories": cat, "applicability": "Synthetic demo scheme (not real)",
            "details": "Fictional scheme used only to demonstrate the software.", "benefits": "None (fictional)",
            "eligibility_text": PASSAGE, "application_process": "", "documents_text": "", "tags": "synthetic|demo",
            "data_origin": "synthetic_fixture", "review_status": status})
        sources.append({"scheme_code": code, "url": url, "source_type": "other", "verification_status": status,
                        "supporting_passage": PASSAGE, "retrieved_at": ""})
        versions.append({"scheme_code": code, "rule_version": 1, "rule_status": status, "effective_from": "", "effective_to": ""})
        groups, conds = _flatten(code, tree)
        for g in groups:
            groups_out.append({"scheme_code": code, "rule_version": 1, **g})
        attrs = set()
        for parent, ordinal, (_, attr, op, value, vtype, unit, desc) in conds:
            attrs.add(attr)
            conds_out.append({"scheme_code": code, "rule_version": 1, "group_id": parent, "ordinal": ordinal,
                              "attribute": attr, "operator": op, "value_type": vtype, "value_json": json.dumps(value),
                              "unit": unit, "valid_from": "", "valid_to": "", "condition_status": status,
                              "condition_description": desc, "source_url": url})
        for attr in sorted(attrs):  # every attribute used by a rule has an explicit, approved dependency record
            deps.append({"scheme_code": code, "dependency_type": "rule_input", "attribute": attr,
                         "depends_on_scheme_code": "", "status": "approved", "note": "Fictional rule input"})
    for code, typ, attr, dep, status, note in _DEPENDENCIES:
        deps.append({"scheme_code": code, "dependency_type": typ, "attribute": attr, "depends_on_scheme_code": dep,
                     "status": status, "note": note})
    _write(out_dir / "schemes.csv", SCHEME_COLS, schemes)
    _write(out_dir / "sources.csv", SOURCE_COLS, sources)
    _write(out_dir / "rule_versions.csv", RULE_VERSION_COLS, versions)
    _write(out_dir / "rule_groups.csv", RULE_GROUP_COLS, groups_out)
    _write(out_dir / "eligibility_rules.csv", RULE_COLS, conds_out)
    _write(out_dir / "dependencies.csv", DEP_COLS, deps)


DEMO_CITIZENS = [
    # (synthetic_ref, display name, email, initial attributes)
    ("SYN-C-0001", "Demo Citizen One (synthetic)", "demo.citizen1@example.com",
     {"age": 58, "gender": "female", "state_of_residence": "Maharashtra", "residence_type": "rural",
      "annual_household_income": 150000, "is_student": False, "has_bpl_card": True, "receiving_schemes": []}),
    ("SYN-C-0002", "Demo Citizen Two (synthetic)", "demo.citizen2@example.com",
     {"age": 20, "gender": "male", "state_of_residence": "Maharashtra", "residence_type": "urban",
      "annual_household_income": 320000, "is_student": True, "education_level": "higher_secondary",
      "employment_status": "unemployed", "owns_agricultural_land": False, "receiving_schemes": []}),
    ("SYN-C-0003", "Demo Citizen Three (synthetic)", "demo.citizen3@example.com",
     {"age": 40, "gender": "other", "state_of_residence": "Kerala", "residence_type": "urban",
      "annual_household_income": 600000, "is_student": False, "receiving_schemes": []}),
]
