"""Reproducible synthetic research harness; uses only the Python standard library.

This harness is deliberately separate from production eligibility APIs. Its independent
reference evaluator evaluates every scheme from a frozen synthetic rule snapshot. No citizen
personal data is read. Output is evidence from the actual run, not a claimed benchmark.
"""
from __future__ import annotations

import csv
import hashlib
import json
import random
import re
import statistics
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ATTRS = ("annual_income", "employment_status", "state", "household_size", "land_acres")
INCOME_LIMITS = (180_000, 240_000, 300_000, 360_000, 450_000, 600_000)
STATES = ("Maharashtra", "Gujarat", "Karnataka", "Rajasthan", "Tamil Nadu")
EMPLOYMENT = ("employed", "unemployed", "self_employed", "student")


def evaluate_condition(value: Any, operator: str, expected: Any) -> bool | None:
    if value is None:
        return None
    try:
        if operator == "<=": return value <= expected
        if operator == "<": return value < expected
        if operator == ">=": return value >= expected
        if operator == ">": return value > expected
        if operator == "==": return value == expected
        if operator == "!=": return value != expected
        if operator == "in": return value in expected
    except (TypeError, ValueError):
        return None
    return None


def evaluate_rule(rule: dict, profile: dict) -> str:
    """Independent reference evaluator. Only approved, unambiguous rules get definitive labels."""
    if rule.get("status") != "APPROVED" or rule.get("ambiguous", False):
        return "UNKNOWN"
    outcomes = [evaluate_condition(profile.get(c["attribute"]), c["operator"], c["value"])
                for c in rule.get("conditions", [])]
    if not outcomes or any(v is None for v in outcomes):
        return "UNKNOWN"
    op = rule.get("logic", "AND")
    passed = all(outcomes) if op == "AND" else any(outcomes)
    return "ELIGIBLE" if passed else "NOT_ELIGIBLE"


def _mock_interpret_event(text: str, expected_changes: dict[str, Any], old_values: dict[str, Any]) -> dict:
    """Parse the generated event template, including multi-attribute sentences; not an LLM."""
    parsed = {}
    for attribute, expected_value in expected_changes.items():
        label = attribute.replace("_", " ")
        old = re.escape(str(old_values[attribute]))
        new = re.escape(str(expected_value))
        pattern = rf"{re.escape(label)} changed from {old} to {new}(?:\.|;|$)"
        if re.search(pattern, text):
            parsed[attribute] = expected_value
    return parsed


def _proposed_evaluate_rule(rule: dict, profile: dict) -> str:
    """Proposed evaluator implementation, separate from the reference function above."""
    if rule.get("status") != "APPROVED" or rule.get("ambiguous", False):
        return "UNKNOWN"
    values = []
    for condition in rule.get("conditions", []):
        actual = profile.get(condition["attribute"], None)
        expected = condition["value"]
        operator = condition["operator"]
        if actual is None:
            return "UNKNOWN"
        try:
            if operator == "<=": ok = actual <= expected
            elif operator == "<": ok = actual < expected
            elif operator == ">=": ok = actual >= expected
            elif operator == ">": ok = actual > expected
            elif operator == "==": ok = actual == expected
            elif operator == "!=": ok = actual != expected
            elif operator == "in": ok = actual in expected
            else: return "UNKNOWN"
        except (TypeError, ValueError):
            return "UNKNOWN"
        values.append(ok)
    if not values: return "UNKNOWN"
    passed = all(values) if rule.get("logic", "AND") == "AND" else any(values)
    return "ELIGIBLE" if passed else "NOT_ELIGIBLE"


def generate_dataset(seed: int = 42, profiles: int = 10, schemes: int = 50, events_per_profile: int = 3,
                     dependency_coverage: float = 1.0) -> dict:
    if profiles < 1 or schemes < 1 or events_per_profile < 1:
        raise ValueError("profiles, schemes, and events_per_profile must be >= 1")
    if not 0 <= dependency_coverage <= 1:
        raise ValueError("dependency_coverage must be between 0 and 1")
    rng = random.Random(seed)
    rules = []
    dependencies = []
    for i in range(schemes):
        attr = ATTRS[i % len(ATTRS)]
        if attr == "annual_income": cond = {"attribute": attr, "operator": "<=", "value": rng.choice(INCOME_LIMITS)}
        elif attr == "employment_status": cond = {"attribute": attr, "operator": "in", "value": ["unemployed", "self_employed"]}
        elif attr == "state": cond = {"attribute": attr, "operator": "==", "value": rng.choice(STATES)}
        elif attr == "household_size": cond = {"attribute": attr, "operator": ">=", "value": rng.randint(2, 6)}
        else: cond = {"attribute": attr, "operator": "<=", "value": rng.choice([0.5, 1.0, 2.0, 3.0])}
        code = f"SYN-{i+1:03d}"
        rules.append({"scheme_code": code, "rule_version": 1, "status": "APPROVED", "ambiguous": False,
                      "logic": "AND", "conditions": [cond]})
        # Controlled missing-dependency injection allows recall/coverage to be tested honestly.
        if rng.random() <= dependency_coverage:
            dependencies.append({"scheme_code": code, "attribute": attr, "status": "APPROVED"})
    citizen_records = []
    for p in range(profiles):
        profile = {"annual_income": rng.choice([160_000, 240_000, 320_000, 420_000, 700_000]),
                   "employment_status": rng.choice(EMPLOYMENT), "state": rng.choice(STATES),
                   "household_size": rng.randint(1, 8), "land_acres": rng.choice([0.0, 0.5, 1.0, 2.5, 5.0])}
        initial_profile = dict(profile)
        events = []
        for e in range(events_per_profile):
            chosen = [rng.choice(ATTRS)]
            # Every third generated event (when possible) changes a second, distinct attribute.
            if len(ATTRS) > 1 and (e + 1) % 3 == 0:
                extra = rng.choice([a for a in ATTRS if a not in chosen])
                chosen.append(extra)
            changes = {}
            old_values = {}
            for attr in chosen:
                old = profile[attr]
                if attr == "annual_income": new = rng.choice([120_000, 240_000, 280_000, 320_000, 500_000, 700_000])
                elif attr == "employment_status": new = rng.choice(EMPLOYMENT)
                elif attr == "state": new = rng.choice(STATES)
                elif attr == "household_size": new = rng.randint(1, 8)
                else: new = rng.choice([0.0, 0.25, 0.5, 1.5, 3.0, 5.0])
                if new == old:
                    if attr == "state": new = STATES[(STATES.index(new) + 1) % len(STATES)]
                    elif attr == "employment_status": new = EMPLOYMENT[(EMPLOYMENT.index(new) + 1) % len(EMPLOYMENT)]
                    elif attr == "annual_income": new = 120_000 if old != 120_000 else 240_000
                    elif attr == "household_size": new = 1 if old != 1 else 2
                    else: new = 0.25 if old != 0.25 else 0.5
                old_values[attr] = old
                changes[attr] = new
                profile[attr] = new
            sentences = [f"{attr.replace('_', ' ')} changed from {old_values[attr]} to {changes[attr]}" for attr in chosen]
            event_text = "My " + "; ".join(sentences) + "."
            event = {"event_id": f"P{p+1:04d}-E{e+1:03d}", "attributes": chosen, "changes": {a: {"old": old_values[a], "new": changes[a]} for a in chosen},
                     "event_text": event_text, "interpreted_changes": _mock_interpret_event(event_text, changes, old_values),
                     "expected_changes": changes, "confirmation_required": True}
            events.append(event)
        citizen_records.append({"profile_id": f"SYN-P{p+1:04d}", "initial_state": initial_profile, "events": events})
    return {"dataset_version": "synthetic-v1", "seed": seed, "config": {"profiles": profiles, "schemes": schemes,
            "events_per_profile": events_per_profile, "dependency_coverage": dependency_coverage},
            "rules": rules, "dependencies": dependencies, "profiles": citizen_records}


def _metric(tp: int, fp: int, fn: int) -> dict:
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"tp": tp, "fp": fp, "fn": fn, "precision": precision, "recall": recall, "f1": f1}


def run_experiment(dataset: dict, *, runs: int = 1) -> dict:
    if runs < 1: raise ValueError("runs must be >= 1")
    rules = dataset["rules"]
    rule_by_code = {r["scheme_code"]: r for r in rules}
    deps = {(d["scheme_code"], d["attribute"]) for d in dataset["dependencies"] if d["status"] == "APPROVED"}
    event_rows = []
    all_transition_tp = all_transition_fp = all_transition_fn = 0
    affected_tp = affected_fp = affected_fn = 0
    interpretation_correct = interpretation_total = 0
    full_scheme_evals = proposed_scheme_evals = full_rule_evals = proposed_rule_evals = 0
    latencies_full, latencies_proposed, latencies_static = [], [], []
    incomplete_events = 0
    unnecessary_scheme_evaluations = 0
    for repeat in range(runs):
        for person in dataset["profiles"]:
            t1 = dict(person["initial_state"])
            for event in person["events"]:
                # Interpretation metric is based on actual generated and parsed payload comparison.
                interpretation_total += len(event["expected_changes"])
                interpretation_correct += sum(event["interpreted_changes"].get(k, object()) == v for k, v in event["expected_changes"].items())
                t2 = dict(t1)
                t2.update(event["interpreted_changes"])
                changed = {k for k in set(t1) | set(t2) if t1.get(k) != t2.get(k)}
                # A: static snapshot baseline evaluates all schemes at the current snapshot, no transitions.
                static_start = time.perf_counter()
                static = {r["scheme_code"]: _proposed_evaluate_rule(r, t2) for r in rules}
                static_ms = (time.perf_counter() - static_start) * 1000
                # B: independent full reference: always evaluates every scheme on T1 and T2.
                full_start = time.perf_counter()
                before = {r["scheme_code"]: evaluate_rule(r, t1) for r in rules}
                after = {r["scheme_code"]: evaluate_rule(r, t2) for r in rules}
                full_ms = (time.perf_counter() - full_start) * 1000
                # Reference affected schemes are derived independently from rule condition inputs.
                relevant = {r["scheme_code"] for r in rules if any(c["attribute"] in changed for c in r["conditions"])}
                selected = {code for code, attr in deps if attr in changed}
                # Proposed method independently evaluates selected schemes at T1 and T2.
                proposed_start = time.perf_counter()
                proposed_before = {code: _proposed_evaluate_rule(rule_by_code[code], t1) for code in selected if code in rule_by_code}
                proposed_after = {code: _proposed_evaluate_rule(rule_by_code[code], t2) for code in selected if code in rule_by_code}
                proposed_ms = (time.perf_counter() - proposed_start) * 1000
                # Only definitive changes count as reference transitions; UNKNOWN is never a definitive label.
                ref_transitions = {code for code in relevant if before[code] in ("ELIGIBLE", "NOT_ELIGIBLE") and after[code] in ("ELIGIBLE", "NOT_ELIGIBLE") and before[code] != after[code]}
                proposed_transitions = {code for code in selected if code in proposed_before and proposed_before[code] in ("ELIGIBLE", "NOT_ELIGIBLE") and proposed_after[code] in ("ELIGIBLE", "NOT_ELIGIBLE") and proposed_before[code] != proposed_after[code]}
                tmet = _metric(len(proposed_transitions & ref_transitions), len(proposed_transitions - ref_transitions), len(ref_transitions - proposed_transitions))
                amet = _metric(len(selected & relevant), len(selected - relevant), len(relevant - selected))
                all_transition_tp += tmet["tp"]; all_transition_fp += tmet["fp"]; all_transition_fn += tmet["fn"]
                affected_tp += amet["tp"]; affected_fp += amet["fp"]; affected_fn += amet["fn"]
                missing_dep = relevant - selected
                if missing_dep: incomplete_events += 1
                unnecessary_scheme_evaluations += len(selected - relevant) * 2
                # Both temporal approaches evaluate T1 and T2, so counts include both snapshots.
                full_scheme_evals += len(rules) * 2; proposed_scheme_evals += len(selected) * 2
                full_rule_evals += sum(len(r["conditions"]) for r in rules) * 2
                proposed_rule_evals += sum(len(rule_by_code[c]["conditions"]) * 2 for c in selected if c in rule_by_code)
                latencies_full.append(full_ms); latencies_proposed.append(proposed_ms); latencies_static.append(static_ms)
                event_rows.append({"run": repeat + 1, "profile_id": person["profile_id"], "event_id": event["event_id"], "event_attributes": event["attributes"],
                    "changed_attributes": sorted(changed), "static_snapshot_scheme_count": len(static), "full_catalogue_scheme_count": len(rules),
                    "selected_scheme_codes": sorted(selected), "selected_scheme_count": len(selected),
                    "reference_relevant_scheme_codes": sorted(relevant), "missing_dependency_scheme_codes": sorted(missing_dep),
                    "reference_transition_scheme_codes": sorted(ref_transitions), "proposed_transition_scheme_codes": sorted(proposed_transitions),
                    "coverage_complete_for_event": not bool(missing_dep), "static_ms": round(static_ms, 6), "full_reevaluation_ms": round(full_ms, 6),
                    "affected_precision": amet["precision"], "affected_recall": amet["recall"], "transition_f1": tmet["f1"],
                    "proposed_reevaluation_ms": round(proposed_ms, 6), "explanation_evidence": [{"scheme_code": c, "rule_version": rule_by_code[c]["rule_version"], "conditions": rule_by_code[c]["conditions"],
                                               "t1": proposed_before[c], "t2": proposed_after[c]} for c in sorted(proposed_transitions)]})
                # T1 is immutable: create a new dict on each event and do not mutate t1.
                t1 = t2
    affected_metrics = _metric(affected_tp, affected_fp, affected_fn)
    transition_metrics = _metric(all_transition_tp, all_transition_fp, all_transition_fn)
    scheme_reduction = (full_scheme_evals - proposed_scheme_evals) / full_scheme_evals * 100 if full_scheme_evals else 0.0
    rule_reduction = (full_rule_evals - proposed_rule_evals) / full_rule_evals * 100 if full_rule_evals else 0.0
    frozen_rule_snapshot = json.dumps({"rules": dataset["rules"], "dependencies": dataset["dependencies"]}, sort_keys=True, separators=(",", ":"))
    rule_snapshot_sha256 = hashlib.sha256(frozen_rule_snapshot.encode("utf-8")).hexdigest()
    return {"experiment_version": "research-harness-v1", "dataset_version": dataset["dataset_version"], "seed": dataset["seed"],
        "rule_snapshot_sha256": rule_snapshot_sha256, "config": dataset["config"], "runs": runs, "counts": {"profiles": len(dataset["profiles"]), "events_per_profile": dataset["config"]["events_per_profile"],
        "events_processed": len(event_rows), "schemes": len(rules), "approved_rule_versions": sorted({r["rule_version"] for r in rules}),
        "dependency_records": len(dataset["dependencies"]), "incomplete_dependency_events": incomplete_events},
        "metrics": {"event_interpretation_accuracy": interpretation_correct / interpretation_total if interpretation_total else 0.0,
        "affected_scheme_precision_recall_f1": affected_metrics, "transition_precision_recall_f1": transition_metrics,
        "evaluation_reduction_percent": scheme_reduction, "individual_rule_evaluation_reduction_percent": rule_reduction,
        "full_scheme_evaluations": full_scheme_evals, "proposed_scheme_evaluations": proposed_scheme_evals,
        "static_snapshot_scheme_evaluations": len(event_rows) * len(rules),
        "full_individual_rule_evaluations": full_rule_evals, "proposed_individual_rule_evaluations": proposed_rule_evals,
        "unnecessary_scheme_state_evaluations": unnecessary_scheme_evaluations,
        "mean_full_reevaluation_ms": statistics.fmean(latencies_full) if latencies_full else 0.0,
        "mean_proposed_reevaluation_ms": statistics.fmean(latencies_proposed) if latencies_proposed else 0.0,
        "mean_static_snapshot_ms": statistics.fmean(latencies_static) if latencies_static else 0.0,
        "explanation_correctness": (sum(1 for row in event_rows for x in row["explanation_evidence"] if x["rule_version"] == 1 and x["t1"] in ("ELIGIBLE", "NOT_ELIGIBLE") and x["t2"] in ("ELIGIBLE", "NOT_ELIGIBLE") and x["t1"] != x["t2"]) / sum(len(row["explanation_evidence"]) for row in event_rows) if any(row["explanation_evidence"] for row in event_rows) else 0.0)},
        "metric_notes": {"interpretation": "exact match of deterministic mock parser output to synthetic intended changes; not live LLM performance",
        "affected_scheme_ground_truth": "schemes whose frozen rule conditions consume at least one changed attribute; computed independently of dependencies",
        "transition_ground_truth": "definitive ELIGIBLE/NOT_ELIGIBLE status change under full-catalogue evaluation; UNKNOWN excluded",
        "explanation_correctness": "checks generated structured explanation evidence refers to a present frozen rule version; does not assess natural-language quality",
        "timing": "local wall-clock Python execution; machine-dependent, not a production latency claim",
        "evaluation_reduction": "scheme evaluations across both T1 and T2 snapshots for each event. Rule-evaluation counts are reported separately",
        "zero_denominator": "precision/recall/F1 are 0.0 when their denominator is zero"}, "events": event_rows}


def write_results(result: dict, output_dir: str | Path, dataset: dict | None = None) -> None:
    out = Path(output_dir); out.mkdir(parents=True, exist_ok=True)
    (out / "experiment_results.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    rows = result["events"]
    with (out / "event_records.csv").open("w", newline="", encoding="utf-8") as f:
        fields = ["run", "profile_id", "event_id", "event_attributes", "changed_attributes", "static_snapshot_scheme_count", "full_catalogue_scheme_count", "selected_scheme_count", "selected_scheme_codes", "reference_relevant_scheme_codes", "missing_dependency_scheme_codes", "reference_transition_scheme_codes", "proposed_transition_scheme_codes", "coverage_complete_for_event", "static_ms", "full_reevaluation_ms", "proposed_reevaluation_ms", "affected_precision", "affected_recall", "transition_f1"]
        writer = csv.DictWriter(f, fieldnames=fields); writer.writeheader()
        for row in rows: writer.writerow({k: json.dumps(row[k]) if isinstance(row[k], (list, dict)) else row[k] for k in fields})
    snapshot = {k: result[k] for k in ("dataset_version", "seed", "config", "counts", "rule_snapshot_sha256")}
    (out / "dataset_snapshot.json").write_text(json.dumps(snapshot, indent=2), encoding="utf-8")
    if dataset is not None:
        (out / "synthetic_dataset_snapshot.json").write_text(json.dumps(dataset, indent=2), encoding="utf-8")
