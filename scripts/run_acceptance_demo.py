#!/usr/bin/env python3
"""Deterministic, synthetic acceptance scenario for the approved income threshold."""
import json
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.evaluation.research import evaluate_rule


def main():
    rule = {"scheme_code": "SYN-INCOME-300K", "rule_version": 1, "status": "APPROVED", "ambiguous": False,
            "logic": "AND", "conditions": [{"attribute": "annual_income", "operator": "<=", "value": 300000}],
            "source_evidence": {"source_type": "SYNTHETIC_TEST_FIXTURE", "note": "Acceptance fixture only; not a real government scheme"}}
    t1 = {"annual_income": 320000}
    event = {"attribute": "annual_income", "old": 320000, "new": 240000, "confirmed": False}
    before_snapshot = dict(t1)
    if event["old"] != t1["annual_income"]: raise SystemExit("old-value validation failed")
    event["confirmed"] = True  # simulated explicit confirmation after validation
    if not event["confirmed"]: raise SystemExit("confirmation required")
    t2 = {**t1, event["attribute"]: event["new"]}
    old_result = evaluate_rule(rule, t1)
    new_result = evaluate_rule(rule, t2)
    assert t1 == before_snapshot, "T1 must remain unchanged"
    assert old_result == "NOT_ELIGIBLE" and new_result == "ELIGIBLE"
    result = {"advisory_only": True, "synthetic_data_only": True, "rule_version": rule["rule_version"],
        "t1": t1, "event": event, "t2": t2, "t1_unchanged": t1 == before_snapshot,
        "condition": "annual_income <= 300000", "condition_t1": old_result, "condition_t2": new_result,
        "transition": "NEWLY_ELIGIBLE", "explanation": "Annual family income changed from ₹3,20,000 to ₹2,40,000. The approved synthetic condition annual_income <= ₹3,00,000 failed at T1 and passed at T2. This is an advisory synthetic test, not a government decision.",
        "evidence": rule["source_evidence"], "dependencies": [{"attribute": "annual_income", "status": "APPROVED", "reason": "explicit test dependency"}],
        "selection_reason": "selected because the approved dependency names annual_income"}
    out = ROOT / "evaluation" / "acceptance_demo.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(result, indent=2, ensure_ascii=False))

if __name__ == "__main__": main()
