#!/usr/bin/env python3
"""Offline smoke tests for query planning and selected-cohort scheme aliases."""
from __future__ import annotations

import csv
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
PROJECT = BACKEND.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.chat.intents import Intent, topics_of
from app.chat.query import scheme_query_plan
from app.chat.query_intelligence import build_query_plan
from app.chat.schemes import SCHEME_ALIASES, alias_matches


def main() -> int:
    cohort_path = PROJECT / "data" / "raw" / "selected_50_schemes.csv"
    with cohort_path.open(newline="", encoding="utf-8-sig") as stream:
        rows = list(csv.DictReader(stream))
    slugs = {row["slug"] for row in rows if row.get("slug")}
    assert len(rows) == 50, f"Expected selected cohort 50, found {len(rows)}"
    assert slugs == set(SCHEME_ALIASES), f"Alias map mismatch: {sorted(slugs ^ set(SCHEME_ALIASES))}"

    checks = []
    def check(label: str, condition: bool) -> None:
        assert condition, label
        checks.append(label)
        print(f"PASS: {label}")

    broad = build_query_plan("Can you help me find schemes that might be relevant to my circumstances?")
    check("broad, unstructured discovery uses deterministic eligibility routing", broad.intent is Intent.ELIGIBILITY_CHECK and broad.requests_discovery)

    from app.chat.intents import correct_common_query_typos
    typo_scheme = correct_common_query_typos("is aadhar mandetory for joining atal penson yojna?")
    check("common misspellings still resolve a named scheme alias", "MYS-apy" in alias_matches(typo_scheme))

    profile = build_query_plan("Based on my saved profile, what details do you currently have about me?")
    check("saved-profile questions route to the authenticated profile capability", profile.intent is Intent.PROFILE_SUMMARY)

    combined = build_query_plan("What do you know about me, and which schemes might suit my saved circumstances?")
    check("profile summary and scheme discovery can be planned together", combined.multi_intents == (Intent.PROFILE_SUMMARY.value, Intent.ELIGIBILITY_CHECK.value))

    multi = "For PMAY Urban, explain eligibility, benefits, required documents and how to apply."
    facets = set(topics_of(multi))
    planned = scheme_query_plan("Pradhan Mantri Awas Yojana - Urban", multi, topics=topics_of(multi))
    check("multi-facet questions retain all four topics", facets == {"eligibility", "benefits", "documents", "application"})
    check("query expansion is bounded and covers every requested topic", len(planned) <= 18 and {t for _, t in planned if t} == facets)

    for phrase, code in {
        "APY": "MYS-apy", "PMJJBY": "MYS-pmjjby", "PMSBY": "MYS-pmsby",
        "PM Kisan": "MYS-pm-kisan", "PMAY Urban": "MYS-pmay-u",
        "PMMVY": "MYS-pmmvy", "PM Internship Scheme": "MYS-pmis",
        "Ladki Bahin": "MYS-mmlby", "Lakshmir Bhandar": "MYS-lbs-wb",
        "NSAP old age pension": "MYS-nsap-ignoaps", "PM Vishwakarma": "MYS-pmv",
    }.items():
        check(f"scheme alias resolves: {phrase}", code in alias_matches(phrase))

    print(f"PASS: aliases are registered for all {len(slugs)}/50 selected cohort schemes")
    print(f"\nQuery intelligence smoke complete: {len(checks) + 1} checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
