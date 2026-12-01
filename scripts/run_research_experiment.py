#!/usr/bin/env python3
"""Run deterministic synthetic baselines and write JSON/CSV records."""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.evaluation.research import generate_dataset, run_experiment, write_results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--profiles", type=int, default=10)
    parser.add_argument("--schemes", type=int, default=50)
    parser.add_argument("--events-per-profile", type=int, default=3)
    parser.add_argument("--dependency-coverage", type=float, default=1.0,
                        help="controlled fraction of generated dependency records retained (0..1)")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--output", default="evaluation/results")
    args = parser.parse_args()
    dataset = generate_dataset(args.seed, args.profiles, args.schemes, args.events_per_profile, args.dependency_coverage)
    result = run_experiment(dataset, runs=args.runs)
    write_results(result, ROOT / args.output, dataset)
    print(json.dumps({"output_dir": str(ROOT / args.output), "counts": result["counts"], "metrics": result["metrics"]}, indent=2))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
