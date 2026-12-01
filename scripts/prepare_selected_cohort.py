#!/usr/bin/env python3
"""Validate and integrate the team's selected 50 schemes into the research catalogue.

This script deliberately does not infer executable eligibility rules from prose.
It joins the selected cohort to the raw MyScheme catalogue, asks the controlled
CSV pipeline to tag the matched scheme records, and writes a transparent
selection manifest plus a review inventory for the distinct attribute labels.

Run from the repository root:
    python scripts/prepare_selected_cohort.py
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
RAW_CATALOGUE = RAW_DIR / "myscheme_catalogue_raw.csv"
SELECTED_CSV = RAW_DIR / "selected_50_schemes.csv"
PROCESSED_DIR = ROOT / "data" / "processed"
CURATED_DIR = ROOT / "data" / "curated"

REQUIRED_SELECTED = {
    "scheme_id", "slug", "scheme_name", "level", "state_or_ut", "category",
    "key_attributes", "temporal_trigger_events", "eligibility_text", "benefits",
}
REQUIRED_RAW = {"scheme_name", "slug", "eligibility", "level"}

# These are review hints only. They are never silently applied to a citizen
# profile or to a rule. Exact matches are the only ones classified as direct.
SUGGESTED_CANONICAL = {
    "bpl_status": "has_bpl_card",
    "disability_pct": "disability_percentage",
    "disability": "disability_percentage (confirm meaning/unit)",
    "residency": "state_of_residence (confirm state vs duration)",
    "age_by_gender": "rule expression over age + gender",
    "marital_status_widow": "marital_status == widowed",
    "category_SC": "social_category == SC",
    "category_SC_ST": "social_category in {SC, ST}",
    "category_BC_EBC": "social_category in {BC, EBC}",
    "category_BC_MBC_DNC": "social_category in {BC, MBC, DNC}",
    "category_OBC_subgroup": "social_category (subgroup taxonomy required)",
    "family_income": "income field (period and family unit must be verified)",
    "household_income": "income field (period and household definition required)",
    "annual_income": "income field (confirm whose annual income)",
    "income": "income field (period and income subject required)",
    "monthly_family_income": "monthly household income (distinct unit)",
    "monthly_income": "monthly income (confirm whose income)",
    "parental_income": "parental income (annual/monthly unit required)",
    "personal_income": "personal income (annual/monthly unit required)",
    "land_holding": "land_holding_acres (source unit may differ)",
    "land_biswa": "land_holding in biswa (regional unit conversion required)",
    "domicile_years": "residency_years (confirm domicile definition)",
    "residency_years": "residency_years (derived from residency_since)",
    "urban_residence_since": "urban_residency_since (date/derived duration)",
    "birth_in_delhi": "birth_state == Delhi / derived birthplace predicate",
    "native_of_state": "native_of_state (definition requires source review)",
    "citizenship": "citizenship (new controlled attribute required)",
    "bank_account": "has_bank_account (new controlled attribute required)",
    "existing_lpg_connection": "has_lpg_connection (new controlled attribute required)",
    "other_pension": "receives_other_pension (new controlled attribute required)",
    "other_scholarship": "receives_other_scholarship (new controlled attribute required)",
    "other_housing_aid": "receives_other_housing_aid (new controlled attribute required)",
}


def clean(value: str | None) -> str:
    return re.sub(r"\s+", " ", (value or "").replace("\u00a0", " ").strip())


def norm(value: str | None) -> str:
    return clean(value).casefold()


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    if not path.is_file():
        raise FileNotFoundError(f"Required file not found: {path}")
    with path.open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames:
            raise ValueError(f"CSV has no header: {path}")
        return list(reader.fieldnames), list(reader)


def main() -> int:
    selected_headers, selected_rows = read_csv(SELECTED_CSV)
    raw_headers, raw_rows = read_csv(RAW_CATALOGUE)
    missing = REQUIRED_SELECTED - set(selected_headers)
    if missing:
        raise ValueError(f"Selected CSV missing required columns: {sorted(missing)}")
    missing = REQUIRED_RAW - set(raw_headers)
    if missing:
        raise ValueError(f"Raw catalogue missing required columns: {sorted(missing)}")

    selected_ids = [clean(r["scheme_id"]) for r in selected_rows]
    selected_slugs = [clean(r["slug"]) for r in selected_rows]
    if len(selected_rows) != 50:
        raise ValueError(f"Expected 50 selected rows; found {len(selected_rows)}")
    if len(set(selected_ids)) != 50:
        raise ValueError("Selected scheme_id values are not unique")
    if len(set(selected_slugs)) != 50:
        raise ValueError("Selected slugs are not unique")

    raw_by_slug: dict[str, dict[str, str]] = {}
    duplicate_raw_slugs: set[str] = set()
    for row in raw_rows:
        slug = clean(row.get("slug"))
        if not slug:
            continue
        if slug in raw_by_slug:
            duplicate_raw_slugs.add(slug)
        else:
            raw_by_slug[slug] = row

    missing_slugs: list[str] = []
    name_mismatches: list[str] = []
    eligibility_mismatches: list[str] = []
    selected_manifest: list[dict] = []
    attr_counts: Counter[str] = Counter()
    attr_schemes: dict[str, list[str]] = defaultdict(list)
    level_counts: Counter[str] = Counter()
    state_set: set[str] = set()

    for row in selected_rows:
        slug = clean(row["slug"])
        raw = raw_by_slug.get(slug)
        if raw is None:
            missing_slugs.append(slug)
            continue
        if norm(row["scheme_name"]) != norm(raw.get("scheme_name")):
            name_mismatches.append(clean(row["scheme_id"]))
        if norm(row["eligibility_text"]) != norm(raw.get("eligibility")):
            eligibility_mismatches.append(clean(row["scheme_id"]))

        attrs = [clean(x) for x in (row.get("key_attributes") or "").split(",") if clean(x)]
        events = [clean(x) for x in (row.get("temporal_trigger_events") or "").split(",") if clean(x)]
        for attr in attrs:
            attr_counts[attr] += 1
            attr_schemes[attr].append(clean(row["scheme_id"]))
        level_counts[clean(row.get("level"))] += 1
        if clean(row.get("state_or_ut")):
            state_set.add(clean(row["state_or_ut"]))

        eligibility_hash = hashlib.sha256(clean(row.get("eligibility_text")).encode("utf-8")).hexdigest()
        selected_manifest.append({
            "selected_scheme_id": clean(row["scheme_id"]),
            "scheme_code": f"MYS-{slug}",
            "slug": slug,
            "scheme_name": clean(row["scheme_name"]),
            "government_level": clean(row.get("level")),
            "state_or_ut": clean(row.get("state_or_ut")),
            "category": clean(row.get("category")),
            "key_attributes_raw": attrs,
            "temporal_trigger_events_raw": events,
            "eligibility_text_sha256": eligibility_hash,
            "my_scheme_url_candidate": f"https://www.myscheme.gov.in/schemes/{slug}",
            "source_url_status": "CANDIDATE_UNVERIFIED",
            "rule_status": "NOT_AUTHORED",
            "note": "Metadata only. Do not treat key_attributes or trigger labels as executable rules.",
        })

    if missing_slugs or name_mismatches or eligibility_mismatches:
        raise ValueError(
            "Selected cohort join failed: "
            f"missing={missing_slugs}, name_mismatches={name_mismatches}, "
            f"eligibility_mismatches={eligibility_mismatches}"
        )

    # Import the existing candidate pipeline; it tags cohort rows and keeps all
    # catalogue records in CANDIDATE status without inventing any rules.
    backend_dir = ROOT / "backend"
    # Support both the source repository (<root>/backend/app) and the Docker
    # image (/app/app). The latter copies the installable app package to /app.
    if backend_dir.is_dir():
        sys.path.insert(0, str(backend_dir))
    if (ROOT / "app").is_dir():
        sys.path.insert(0, str(ROOT))
    from app.services.csv_pipeline import build_candidates, validate_dataset
    build_report = build_candidates(RAW_CATALOGUE, PROCESSED_DIR)

    # Re-apply the small, explicitly authored pilot rules after rebuilding the
    # catalogue. build_candidates intentionally refreshes sources.csv from the
    # raw MyScheme export; the pilot seeder restores its separate official-source
    # records and curated candidate rules. Keeping this in one command prevents
    # an idempotent rebuild from leaving dangling source_url references.
    scripts_dir = ROOT / "scripts"
    sys.path.insert(0, str(scripts_dir))
    import seed_pilot_rules
    seed_pilot_rules.main()

    validation = validate_dataset(PROCESSED_DIR)

    CURATED_DIR.mkdir(parents=True, exist_ok=True)
    generated_at = datetime.now(timezone.utc).isoformat()
    manifest = {
        "dataset_name": "Selected 50 Indian Government Welfare Schemes",
        "schema_version": 1,
        "generated_at": generated_at,
        "selection_size": len(selected_manifest),
        "selection_basis_from_team_roadmap": [
            "eligibility text suitable for manual formalisation",
            "coverage of changing citizen-attribute families",
            "diversity of eligibility attributes and scheme categories",
            "Central and State/UT representation",
        ],
        "join_validation": {
            "raw_catalogue_rows": len(raw_rows),
            "selected_rows": len(selected_rows),
            "matched_by_slug": len(selected_manifest),
            "scheme_name_matches": len(selected_manifest) - len(name_mismatches),
            "eligibility_text_matches": len(selected_manifest) - len(eligibility_mismatches),
            "duplicate_raw_slugs_present": sorted(duplicate_raw_slugs),
            "level_counts": dict(level_counts),
            "state_or_ut_count_including_india_label": len(state_set),
        "state_or_ut_count_excluding_india_label": len(state_set - {"India"}),
        },
        "build_candidates_report": build_report,
        "processed_dataset_validation": {
            "ok": validation.ok,
            "errors": validation.errors,
            "warnings": validation.warnings,
            "counts": validation.counts,
        },
        "important_limitations": [
            "The 50 records are catalogue entries, not 50 verified eligibility rule sets.",
            "The MyScheme source URL is a candidate derived from the catalogue slug and must be checked manually.",
            "The original eligibility text is evidence only; no executable rule was generated by this script.",
            "The selected key-attribute labels and temporal trigger labels require semantic mapping and human review.",
        ],
        "schemes": selected_manifest,
    }
    (CURATED_DIR / "selected_50_manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

    # Attribute-frequency and exact-vocabulary inventory for the team to review.
    try:
        from app.core.attributes import ATTRIBUTES
        known = set(ATTRIBUTES)
    except Exception:
        known = set()
    inventory_path = CURATED_DIR / "selected_50_attribute_inventory.csv"
    with inventory_path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=[
            "attribute_label_from_selected_csv", "scheme_count", "selected_scheme_ids",
            "exact_backend_attribute_match", "review_hint", "status",
        ])
        writer.writeheader()
        for attr, count in sorted(attr_counts.items(), key=lambda item: (-item[1], item[0])):
            exact = attr in known
            writer.writerow({
                "attribute_label_from_selected_csv": attr,
                "scheme_count": count,
                "selected_scheme_ids": ",".join(attr_schemes[attr]),
                "exact_backend_attribute_match": str(exact).lower(),
                "review_hint": "Exact key exists; still verify semantics and units" if exact else SUGGESTED_CANONICAL.get(attr, "Needs explicit semantic mapping"),
                "status": "EXACT_KEY_REVIEW_REQUIRED" if exact else "MAPPING_REQUIRED",
            })

    summary = {
        "selected_rows": len(selected_rows),
        "unique_scheme_ids": len(set(selected_ids)),
        "unique_slugs": len(set(selected_slugs)),
        "matched_raw_catalogue_rows": len(selected_manifest),
        "distinct_attribute_labels": len(attr_counts),
        "attribute_labels_exactly_in_backend_vocabulary": sum(1 for x in attr_counts if x in known),
        "attribute_labels_requiring_mapping": sum(1 for x in attr_counts if x not in known),
        "level_counts": dict(level_counts),
        "state_or_ut_count_including_india_label": len(state_set),
        "state_or_ut_count_excluding_india_label": len(state_set - {"India"}),
        "candidate_build_ok": validation.ok,
        "candidate_build_errors": len(validation.errors),
        "verified_rules_created": 0,
        "approved_rules_created": 0,
    }
    (PROCESSED_DIR / "selected_50_validation.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return 0 if validation.ok else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(2)
