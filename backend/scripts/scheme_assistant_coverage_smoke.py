#!/usr/bin/env python3
"""Offline acceptance smoke for all 200 selected-50 scheme assistant prompts.

This checks scheme resolution, intent routing and facet-query planning. It does
not call Ollama, PostgreSQL, official sources, or the eligibility engine.
"""
from __future__ import annotations
import argparse, csv, json, sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

BACKEND = Path(__file__).resolve().parents[1]
PROJECT = BACKEND.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.chat.intents import Intent
from app.chat.query import scheme_query_plan
from app.chat.query_intelligence import build_query_plan
from app.chat.schemes import SCHEME_ALIASES, resolve_schemes

class _Rows:
    def __init__(self, rows): self.rows = rows
    def __iter__(self): return iter([(f"MYS-{row['slug']}", row['scheme_name']) for row in self.rows])
class _ReadOnlyCatalogue:
    def __init__(self, rows): self.rows = rows
    def execute(self, _query): return _Rows(self.rows)

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="evaluation/reports/scheme_assistant_200_query_smoke.json")
    args = parser.parse_args()
    with (PROJECT / "data/raw/selected_50_schemes.csv").open(newline="", encoding="utf-8-sig") as stream:
        selected = list(csv.DictReader(stream))
    bank = json.loads((PROJECT / "data/demo/scheme_assistant_demo_queries.json").read_text(encoding="utf-8"))
    errors = []
    if len(selected) != 50: errors.append(f"selected rows expected 50, got {len(selected)}")
    if set(SCHEME_ALIASES) != {row["slug"] for row in selected}: errors.append("alias map does not match selected 50 slugs")
    if len(bank.get("queries", [])) != 200: errors.append("demo bank must contain exactly 200 prompts")
    if bank.get("scheme_count") != 50: errors.append("demo bank scheme_count must be 50")
    db = _ReadOnlyCatalogue(selected)
    settings = SimpleNamespace(demo_mode=True)
    topic_counts = Counter()
    intent_counts = Counter()
    scheme_counts = Counter()
    multi_facet = 0
    for item in bank.get("queries", []):
        question = item["question"]
        expected = item["scheme_code"]
        resolved = resolve_schemes(db, question, settings)
        codes = [code for code, _name in resolved]
        if codes != [expected]:
            errors.append({"kind": "scheme_resolution", "expected": expected, "actual": codes, "question": question})
            continue
        plan = build_query_plan(question, named_schemes=len(resolved))
        if plan.intent is not Intent.SCHEME_INFO:
            errors.append({"kind": "intent", "scheme": expected, "actual": getattr(plan.intent, "value", None), "question": question})
        if plan.topics:
            searches = scheme_query_plan(resolved[0][1], question, topics=list(plan.topics))
            covered = {topic for _query, topic in searches if topic}
            if covered != set(plan.topics):
                errors.append({"kind": "facet_coverage", "scheme": expected, "expected": list(plan.topics), "actual": sorted(covered)})
            if len(searches) > 18 or not searches:
                errors.append({"kind": "query_bound", "scheme": expected, "count": len(searches)})
        if plan.is_multi_part or len(plan.topics) > 1: multi_facet += 1
        intent_counts[getattr(plan.intent, "value", "none")] += 1
        topic_counts.update(plan.topics)
        scheme_counts[expected] += 1
    report = {
        "checks_are_offline_only": True,
        "database_accessed": False,
        "llm_invoked": False,
        "source_review_changed": False,
        "eligibility_rules_changed": False,
        "selected_scheme_count": len(selected),
        "alias_count": len(SCHEME_ALIASES),
        "prompt_count": len(bank.get("queries", [])),
        "resolved_prompt_count": sum(scheme_counts.values()),
        "multi_facet_prompt_count": multi_facet,
        "intent_counts": dict(intent_counts),
        "topic_counts": dict(topic_counts),
        "prompts_per_scheme": dict(scheme_counts),
        "errors": errors,
        "status": "PASS" if not errors else "FAIL",
        "limitations": [
            "This verifies query planning and alias resolution only, not factual answer quality or live RAG retrieval.",
            "Catalogue fields remain candidate/research text until independently reviewed.",
            "Only approved structured rules may be used for personal eligibility decisions.",
        ],
    }
    output = (PROJECT / args.out).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Selected schemes: {len(selected)} | aliases: {len(SCHEME_ALIASES)}")
    print(f"Prompt bank: {len(bank.get('queries', []))} | resolved: {report['resolved_prompt_count']}")
    print(f"Multi-facet prompts: {multi_facet}")
    print(f"Topics: {dict(topic_counts)}")
    print(f"Intent routes: {dict(intent_counts)}")
    print(f"Status: {report['status']} | failures: {len(errors)}")
    print(f"JSON: {output}")
    return 0 if not errors else 1

if __name__ == "__main__": raise SystemExit(main())
