#!/usr/bin/env python3
"""Read-only offline checks for the RC6 Universal Scheme Assistant release.

Run from the repository root:
    python scripts/run_sprint_checks.py

The default run does not rebuild cohort data, seed rules, access PostgreSQL, call
Ollama, or modify source review status. Use --prepare-selected-cohort only in a
throwaway development copy when you intentionally want to regenerate local cohort
metadata and candidate pilot CSVs.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"


def run(label: str, args: list[str], *, cwd: Path = ROOT) -> None:
    print(f"\n[{label}]", flush=True)
    print("$ " + " ".join(args), flush=True)
    subprocess.run(args, cwd=cwd, check=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--prepare-selected-cohort", action="store_true",
        help="explicitly regenerate local selected-cohort metadata and candidate pilot CSVs before checks",
    )
    args = parser.parse_args()
    py = sys.executable
    try:
        if args.prepare_selected_cohort:
            print("WARNING: this rewrites selected-cohort metadata and candidate pilot CSVs in this worktree.", flush=True)
            print("Do not use this option on a project copy containing local data edits.", flush=True)
            run("Optional cohort preparation (mutates local files)",
                [py, "scripts/prepare_selected_cohort.py"])
        run("1/8 Validate existing processed catalogue (read-only)",
            [py, "-m", "app.cli", "validate-data"], cwd=BACKEND)
        run("2/8 Compile backend, scripts and tests",
            [py, "-m", "compileall", "-q", "backend/app", "backend/migrations", "backend/scripts", "backend/tests", "scripts"])
        tests = [
            "tests/test_query_intelligence.py",
            "tests/test_dependency_scope.py",
            "tests/test_transition_scope.py",
            "tests/test_temporal_schemas.py",
            "tests/test_derived_temporal_attributes.py",
            "tests/test_pilot_rule_dataset.py",
            "tests/test_engine_conditions.py",
            "tests/test_engine_evaluator.py",
            "tests/test_state_schema.py",
            "tests/test_csv_pipeline.py",
            "tests/test_source_fetch.py",
            "tests/test_chat_units.py",
            "tests/test_interpretation.py",
        ]
        run("3/8 Fast deterministic unit suite (one DB-mutating test deselected)",
            [py, "-m", "pytest", "--noconftest", "--no-cov", "-q", *tests,
             "-k", "not import_is_idempotent_and_preserves_review_state"], cwd=BACKEND)
        run("4/8 Query-intelligence smoke checks",
            [py, "scripts/query_intelligence_smoke.py"], cwd=BACKEND)
        run("5/8 Resolve all 200 prompts across the selected 50 schemes",
            [py, "scripts/scheme_assistant_coverage_smoke.py"], cwd=BACKEND)
        run("6/8 Audit selected-cohort catalogue fields and prompt bank",
            [py, "scripts/scheme_cohort_coverage_audit.py"], cwd=BACKEND)
        run("7/8 Grounded RAG answer-quality smoke checks",
            [py, "scripts/rag_answer_quality_smoke.py"], cwd=BACKEND)
        run("8/8 Decimal-formatted benefit amount regressions",
            [py, "scripts/test_answer_quality_decimal_amounts.py"], cwd=BACKEND)
    except subprocess.CalledProcessError as exc:
        print(f"\nFAILED: command exited with status {exc.returncode}", file=sys.stderr)
        return exc.returncode or 1
    print("\nAll read-only offline checks passed. Run frontend, live Ollama and disposable-PostgreSQL checks separately.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
