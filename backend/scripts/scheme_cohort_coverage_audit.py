#!/usr/bin/env python3
"""Offline coverage audit for the selected 50 scheme catalogue and assistant demo bank.

This validates local CSV/JSON assets and scheme aliases only. It does not connect to
PostgreSQL, index documents, verify government sources, or approve scheme records/rules.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
PROJECT = BACKEND.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.chat.schemes import SCHEME_ALIASES

FIELD_MAP = {
    "details": "details",
    "eligibility": "eligibility_text",
    "benefits": "benefits",
    "documents": "documents_text",
    "application": "application_process",
}


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8-sig") as stream:
        return list(csv.DictReader(stream))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="evaluation/reports/scheme_cohort_coverage_audit.json")
    args = parser.parse_args()

    selected = read_csv(PROJECT / "data/raw/selected_50_schemes.csv")
    processed = read_csv(PROJECT / "data/processed/schemes.csv")
    by_slug = {row.get("slug", ""): row for row in processed if row.get("slug")}
    query_bank = json.loads((PROJECT / "data/demo/scheme_assistant_demo_queries.json").read_text(encoding="utf-8"))

    errors: list[str] = []
    if len(selected) != 50:
        errors.append(f"selected cohort expected 50 rows, found {len(selected)}")
    slugs = [row.get("slug", "") for row in selected]
    if len(set(slugs)) != len(slugs):
        errors.append("selected cohort contains duplicate slugs")
    alias_slugs = set(SCHEME_ALIASES)
    if alias_slugs != set(slugs):
        errors.append(f"alias coverage mismatch: missing={sorted(set(slugs)-alias_slugs)}, extra={sorted(alias_slugs-set(slugs))}")

    scheme_rows = []
    field_counts: Counter[str] = Counter()
    for row in selected:
        slug = row.get("slug", "")
        catalog = by_slug.get(slug)
        if catalog is None:
            errors.append(f"processed catalogue record missing for slug {slug}")
            continue
        available = []
        missing = []
        for label, column in FIELD_MAP.items():
            value = (catalog.get(column) or "").strip()
            if value:
                available.append(label)
                field_counts[label] += 1
            else:
                missing.append(label)
        scheme_rows.append({
            "scheme_code": f"MYS-{slug}",
            "slug": slug,
            "scheme_name": row.get("scheme_name", catalog.get("name", slug)),
            "available_catalogue_fields": available,
            "missing_catalogue_fields": missing,
            "review_status": catalog.get("review_status", "candidate"),
        })

    query_counts = Counter(item.get("scheme_code") for item in query_bank.get("queries", []))
    if query_bank.get("scheme_count") != 50:
        errors.append(f"demo query bank scheme_count is {query_bank.get('scheme_count')}, expected 50")
    if len(query_bank.get("queries", [])) != 200:
        errors.append(f"demo query bank expected 200 prompts, found {len(query_bank.get('queries', []))}")
    missing_query_sets = [f"MYS-{slug}" for slug in slugs if query_counts.get(f"MYS-{slug}", 0) != 4]
    if missing_query_sets:
        errors.append(f"demo prompt bank must contain 4 prompts per selected scheme: {missing_query_sets}")

    curated = query_bank.get("curated_teacher_demo", [])
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "database_accessed": False,
        "source_review_changed": False,
        "eligibility_rules_changed": False,
        "selected_scheme_count": len(selected),
        "processed_catalogue_match_count": len(scheme_rows),
        "alias_count": len(alias_slugs),
        "demo_prompt_count": len(query_bank.get("queries", [])),
        "demo_prompts_per_scheme": 4,
        "curated_teacher_demo_prompts": len(curated),
        "catalogue_field_coverage": {
            field: {"available": field_counts[field], "total": len(scheme_rows)}
            for field in FIELD_MAP
        },
        "schemes": scheme_rows,
        "curated_teacher_demo": curated,
        "errors": errors,
        "status": "PASS" if not errors else "FAIL",
        "limitations": [
            "Catalogue fields are research/candidate data and are not approved eligibility rules.",
            "This file audit does not prove that rows are present in the live PostgreSQL database or retrieved by RAG.",
            "Source review and government verification are separate human review steps.",
        ],
    }
    output = (PROJECT / args.out).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Selected scheme records: {len(selected)}")
    print(f"Processed catalogue matches: {len(scheme_rows)}")
    print(f"Aliases: {len(alias_slugs)}/{len(selected)}")
    print(f"Demo prompts: {len(query_bank.get('queries', []))} (4 per selected scheme)")
    print("Catalogue fields:")
    for field, counts in report["catalogue_field_coverage"].items():
        print(f"  {field}: {counts['available']}/{counts['total']}")
    print(f"Status: {report['status']}")
    for error in errors:
        print(f"ERROR: {error}")
    print(f"JSON: {output}")
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
