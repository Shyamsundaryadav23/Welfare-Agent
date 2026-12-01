#!/usr/bin/env python3
"""Run offline Prompt 5 acceptance checks and reproducible synthetic experiments."""
from __future__ import annotations
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def run(cmd: list[str]) -> None:
    print("$", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=ROOT, check=True)

def main() -> int:
    run([sys.executable, "-m", "unittest", "discover", "-s", "scripts/tests", "-p", "test_*.py", "-v"])
    run([sys.executable, "scripts/run_acceptance_demo.py"])
    run([sys.executable, "scripts/run_research_experiment.py", "--seed", "42", "--profiles", "3", "--schemes", "50", "--events-per-profile", "3", "--dependency-coverage", "1.0", "--output", "evaluation/reproducible_runs/complete_coverage"])
    run([sys.executable, "scripts/run_research_experiment.py", "--seed", "42", "--profiles", "3", "--schemes", "50", "--events-per-profile", "3", "--dependency-coverage", "0.5", "--output", "evaluation/reproducible_runs/incomplete_coverage"])
    complete = json.loads((ROOT / "evaluation/reproducible_runs/complete_coverage/experiment_results.json").read_text(encoding="utf-8"))
    incomplete = json.loads((ROOT / "evaluation/reproducible_runs/incomplete_coverage/experiment_results.json").read_text(encoding="utf-8"))
    assert complete["counts"]["events_processed"] == 9
    assert complete["counts"]["schemes"] == 50
    assert complete["counts"]["incomplete_dependency_events"] == 0
    assert complete["metrics"]["affected_scheme_precision_recall_f1"]["recall"] == 1.0
    assert incomplete["counts"]["incomplete_dependency_events"] > 0
    assert incomplete["metrics"]["affected_scheme_precision_recall_f1"]["recall"] < 1.0
    report = {
      "status": "PASS",
      "scope": "offline synthetic research harness only; not full API/database/frontend acceptance",
      "checks": {"standalone_tests": "passed", "income_threshold_acceptance": "passed", "full_coverage_experiment": "passed", "incomplete_coverage_experiment": "passed"},
      "complete_coverage": {"counts": complete["counts"], "metrics": complete["metrics"], "rule_snapshot_sha256": complete["rule_snapshot_sha256"]},
      "incomplete_coverage": {"counts": incomplete["counts"], "metrics": incomplete["metrics"], "rule_snapshot_sha256": incomplete["rule_snapshot_sha256"]},
    }
    (ROOT / "evaluation/reproducible_runs/verification_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"status": "PASS", "report": "evaluation/reproducible_runs/verification_report.json", "complete_coverage_reduction_percent": complete["metrics"]["evaluation_reduction_percent"], "incomplete_coverage_recall": incomplete["metrics"]["affected_scheme_precision_recall_f1"]["recall"]}, indent=2))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
