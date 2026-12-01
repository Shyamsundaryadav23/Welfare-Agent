#!/usr/bin/env python3
"""Create a small, source-backed *candidate* rule set for three selected schemes.

Nothing is marked verified or approved. A human reviewer must check the linked
official pages and the precise scope before changing review status in the admin UI.
This script is idempotent and only manages the three pilot schemes (S16-S18).
"""
from __future__ import annotations

import csv
import json
import re
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
PROCESSED = ROOT / "data" / "processed"
CURATED = ROOT / "data" / "curated"

PILOTS = {
    "S16": {
        "slug": "pmjjby",
        "source_url": "https://financialservices.gov.in/pmjjby",
        # Do not prefill a paraphrase and present it as evidence. Reviewers must
        # paste the exact relevant passage from the official page before approval.
        "source_passage": "",
        "source_note": "New enrolment eligibility only. Auto-debit consent and one-account restriction are enrolment/administrative checks not represented as profile eligibility predicates in this pilot.",
        "conditions": [
            ("age", "between", "number_range", [18, 50], "years", "Applicant is in the stated 18–50 age group for joining."),
            ("has_participating_bank_or_post_office_account", "eq", "boolean", True, "", "Applicant holds an individual account at a participating bank or post office."),
        ],
    },
    "S17": {
        "slug": "pmsby",
        "source_url": "https://financialservices.gov.in/pmsby",
        "source_passage": "",
        "source_note": "New enrolment eligibility only. Auto-debit consent and the one-account restriction are enrolment checks; renewal/coverage termination is not modelled in this pilot rule.",
        "conditions": [
            ("age", "between", "number_range", [18, 70], "years", "Applicant is in the stated 18–70 age group for joining."),
            ("has_participating_bank_or_post_office_account", "eq", "boolean", True, "", "Applicant holds an individual account at a participating bank or post office."),
        ],
    },
    "S18": {
        "slug": "apy",
        "source_url": "https://www.pfrda.org.in/w/faqs/atal-pension-yojana",
        "source_passage": "",
        "source_note": "Scope is a new APY applicant. Version 1 models eligibility before 1 October 2022. Version 2 adds the income-tax-payer exclusion for new applications from 1 October 2022; existing subscribers are outside that exclusion's new-account scope.",
        "conditions_v1": [
            ("age", "between", "number_range", [18, 40], "years", "Applicant is in the stated 18–40 age group for joining."),
            ("is_indian_citizen", "eq", "boolean", True, "", "APY is open to Indian citizens."),
            ("has_savings_bank_or_post_office_savings_account", "eq", "boolean", True, "", "Applicant holds a savings bank or post-office savings bank account."),
        ],
        "conditions_v2": [
            ("age", "between", "number_range", [18, 40], "years", "Applicant is in the stated 18–40 age group for joining."),
            ("is_indian_citizen", "eq", "boolean", True, "", "APY is open to Indian citizens."),
            ("has_savings_bank_or_post_office_savings_account", "eq", "boolean", True, "", "Applicant holds a savings bank or post-office savings bank account."),
            ("is_or_has_been_income_tax_payer", "eq", "boolean", False, "", "For new applications from 1 October 2022, an applicant who is or has been an income-tax payer is excluded."),
        ],
    },
}

HEADERS = {
    "sources.csv": ["scheme_code", "url", "source_type", "verification_status", "supporting_passage", "retrieved_at"],
    "rule_versions.csv": ["scheme_code", "rule_version", "rule_status", "effective_from", "effective_to"],
    "rule_groups.csv": ["scheme_code", "rule_version", "group_id", "parent_group_id", "operator", "ordinal", "label"],
    "eligibility_rules.csv": ["scheme_code", "rule_version", "group_id", "ordinal", "attribute", "operator", "value_type", "value_json", "unit", "valid_from", "valid_to", "condition_status", "condition_description", "source_url"],
    "dependencies.csv": ["scheme_code", "dependency_type", "attribute", "depends_on_scheme_code", "status", "note"],
}


def read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def write_csv(path: Path, header: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=header)
        writer.writeheader()
        writer.writerows(rows)


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip()).casefold()


def main() -> int:
    selected = read_csv(RAW / "selected_50_schemes.csv")
    by_id = {r["scheme_id"]: r for r in selected}
    for sid, spec in PILOTS.items():
        if sid not in by_id or by_id[sid]["slug"] != spec["slug"]:
            raise SystemExit(f"Selected cohort mismatch for {sid}; expected slug {spec['slug']!r}.")
    catalogue = read_csv(PROCESSED / "schemes.csv")
    catalogue_by_slug = {r["slug"]: r for r in catalogue}
    for sid, spec in PILOTS.items():
        row = catalogue_by_slug.get(spec["slug"])
        if not row or row["scheme_code"] != f"MYS-{spec['slug']}" or normalize(row["name"]) != normalize(by_id[sid]["scheme_name"]):
            raise SystemExit(f"Scheme {sid} is not present and correctly joined in data/processed/schemes.csv. Run prepare_selected_cohort.py first.")

    # Start with all other rows, then deterministically replace this pilot's rows.
    for fname, header in HEADERS.items():
        path = PROCESSED / fname
        rows = read_csv(path)
        if fname == "sources.csv":
            pilot_urls = {(f"MYS-{v['slug']}", v["source_url"]) for v in PILOTS.values()}
            rows = [r for r in rows if (r["scheme_code"], r["url"]) not in pilot_urls]
        elif fname == "dependencies.csv":
            codes = {f"MYS-{v['slug']}" for v in PILOTS.values()}
            rows = [r for r in rows if r["scheme_code"] not in codes]
        else:
            codes = {f"MYS-{v['slug']}" for v in PILOTS.values()}
            rows = [r for r in rows if r["scheme_code"] not in codes]
        if fname == "sources.csv":
            for sid, spec in PILOTS.items():
                rows.append({"scheme_code": f"MYS-{spec['slug']}", "url": spec["source_url"],
                             "source_type": "central_official", "verification_status": "candidate",
                             "supporting_passage": spec["source_passage"], "retrieved_at": date.today().isoformat()})
        elif fname == "rule_versions.csv":
            for sid, spec in PILOTS.items():
                code = f"MYS-{spec['slug']}"
                if sid in ("S16", "S17"):
                    rows.append({"scheme_code": code, "rule_version": "1", "rule_status": "candidate",
                                 "effective_from": "", "effective_to": ""})
                else:
                    rows.extend([
                        {"scheme_code": code, "rule_version": "1", "rule_status": "candidate",
                         "effective_from": "", "effective_to": "2022-10-01T00:00:00+00:00"},
                        {"scheme_code": code, "rule_version": "2", "rule_status": "candidate",
                         "effective_from": "2022-10-01T00:00:00+00:00", "effective_to": ""},
                    ])
        elif fname == "rule_groups.csv":
            for sid, spec in PILOTS.items():
                code = f"MYS-{spec['slug']}"
                versions = [1] if sid in ("S16", "S17") else [1, 2]
                for ver in versions:
                    rows.append({"scheme_code": code, "rule_version": str(ver), "group_id": f"{sid}-V{ver}-ROOT",
                                 "parent_group_id": "", "operator": "AND", "ordinal": "0",
                                 "label": f"{sid} version {ver} candidate joining conditions"})
        elif fname == "eligibility_rules.csv":
            for sid, spec in PILOTS.items():
                code = f"MYS-{spec['slug']}"
                versions = [1] if sid in ("S16", "S17") else [1, 2]
                for ver in versions:
                    conds = spec["conditions"] if sid in ("S16", "S17") else spec[f"conditions_v{ver}"]
                    for ordinal, (attr, op, vt, value, unit, desc) in enumerate(conds):
                        rows.append({"scheme_code": code, "rule_version": str(ver), "group_id": f"{sid}-V{ver}-ROOT",
                                     "ordinal": str(ordinal), "attribute": attr, "operator": op,
                                     "value_type": vt, "value_json": json.dumps(value), "unit": unit,
                                     "valid_from": "", "valid_to": "", "condition_status": "candidate",
                                     "condition_description": desc, "source_url": spec["source_url"]})
        elif fname == "dependencies.csv":
            for sid, spec in PILOTS.items():
                code = f"MYS-{spec['slug']}"
                versions = [spec["conditions"]] if sid in ("S16", "S17") else [spec["conditions_v1"], spec["conditions_v2"]]
                attrs = sorted({cond[0] for version in versions for cond in version})
                for attr in attrs:
                    rows.append({"scheme_code": code, "dependency_type": "rule_input", "attribute": attr,
                                 "depends_on_scheme_code": "", "status": "candidate",
                                 "note": "Derived from candidate structured rule; approve only after second-person rule review."})
        write_csv(path, header, rows)

    notes = [
        "# Pilot rule review notes — S16 to S18", "",
        "These three rule sets are machine-readable CANDIDATE proposals, not approved eligibility determinations.",
        "A researcher and a second reviewer must verify each condition against the linked official source and record approval in the admin workflow before the engine may return authoritative ELIGIBLE / NOT_ELIGIBLE results.",
        "",
    ]
    for sid, spec in PILOTS.items():
        notes += [f"## {sid} — {by_id[sid]['scheme_name']}", f"- MyScheme slug: `{spec['slug']}`",
                  f"- Official source: {spec['source_url']}", f"- Scope note: {spec['source_note']}",
                  "- Supporting passage: NOT YET CAPTURED — reviewer must paste the exact official wording in the review UI.",
                  f"- Selected dataset text: {by_id[sid]['eligibility_text']}", ""]
    notes += ["## Important interpretation boundaries",
              "- The current `age` attribute is completed calendar years. Before approving an age condition, verify the source's exact rule for age at entry/nearest birthday and boundary dates. The present pilot age ranges are candidates, not a substitute for that check.",
              "- APY's official FAQ specifies that joining is allowed through the 40th birthday. The current completed-years `age between 18 and 40` candidate does not yet represent the one-day-after-40th-birthday boundary precisely; do not approve APY until a date-precise age predicate or equivalent tested rule is implemented.",
              "- PMJJBY/PMSBY: the modelled decision is eligibility to join/enrol, not current insurance coverage, renewal, claim acceptance, or cover termination.",
              "- PMJJBY/PMSBY auto-debit consent and one-account restrictions are enrolment/process checks. They are disclosed but not silently inferred from the profile.",
              "- APY: the income-tax-payer exclusion is represented by a separate rule version effective 1 October 2022, for new account openings. Existing subscriber treatment is not modelled as new-account eligibility.",
              "- These three schemes are a pilot slice, not completion of all 50. Other selected schemes remain unmodelled until separately sourced and reviewed.", ""]
    (CURATED / "pilot_rule_review.md").write_text("\n".join(notes), encoding="utf-8")

    print(json.dumps({"pilot_schemes": ["MYS-pmjjby", "MYS-pmsby", "MYS-apy"],
                      "rule_versions": 4, "conditions": sum(len(PILOTS[s]["conditions"]) if s in ("S16", "S17") else len(PILOTS[s]["conditions_v1"]) + len(PILOTS[s]["conditions_v2"]) for s in PILOTS),
                      "dependencies": sum(len({c[0] for c in (PILOTS[s].get("conditions", []) + PILOTS[s].get("conditions_v1", []) + PILOTS[s].get("conditions_v2", []))}) for s in PILOTS),
                      "status": "CANDIDATE_ONLY", "source_review_required": True,
                      "output": "data/processed/*.csv and data/curated/pilot_rule_review.md"}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
