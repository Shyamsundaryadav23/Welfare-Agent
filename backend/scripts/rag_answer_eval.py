from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.agents.llm import get_llm_client
from app.chat import guards
from app.core.config import get_settings
from app.database.session import get_sessionmaker
from app.retrieval.answer import answer_question
from app.retrieval.embeddings import get_embedder


# These are diagnostic prompts, not pre-labelled factual answers. They cover the three
# pilot schemes currently represented by reviewed/candidate sources in the local corpus.
CASES = [
    {
        "case_id": "apy_aadhaar_enrolment_later",
        "scheme_code": "MYS-apy",
        "topic": "requirement_timing",
        "question": "When joining Atal Pension Yojana, is Aadhaar mandatory at enrolment, or can it be provided later?",
    },
    {
        "case_id": "apy_joining_age",
        "scheme_code": "MYS-apy",
        "topic": "eligibility",
        "question": "What age range applies to joining Atal Pension Yojana?",
    },
    {
        "case_id": "apy_pension_benefit",
        "scheme_code": "MYS-apy",
        "topic": "benefit",
        "question": "What pension benefit is available under Atal Pension Yojana?",
    },
    {
        "case_id": "pmjjby_death_benefit",
        "scheme_code": "MYS-pmjjby",
        "topic": "benefit",
        "question": "What death benefit does PMJJBY provide to the nominee?",
    },
    {
        "case_id": "pmjjby_lien_accident_exception",
        "scheme_code": "MYS-pmjjby",
        "topic": "exception",
        "question": "Does the 30-day lien period under PMJJBY apply when the member dies due to an accident?",
    },
    {
        "case_id": "pmjjby_road_accident_day10",
        "scheme_code": "MYS-pmjjby",
        "topic": "multi_fact_exception",
        "question": "A person joins PMJJBY and dies in a road accident 10 days later. Can the nominee claim the insurance benefit?",
    },
    {
        "case_id": "pmjjby_non_accident_first30_days",
        "scheme_code": "MYS-pmjjby",
        "topic": "exception",
        "question": "What happens if an enrolled member dies from a non-accidental cause during the first 30 days of PMJJBY?",
    },
    {
        "case_id": "pmjjby_annual_premium",
        "scheme_code": "MYS-pmjjby",
        "topic": "premium",
        "question": "What annual premium does a member pay for PMJJBY?",
    },
    {
        "case_id": "pmsby_accidental_benefit",
        "scheme_code": "MYS-pmsby",
        "topic": "benefit",
        "question": "What insurance benefits are available under PMSBY for accidental death and disability?",
    },
    {
        "case_id": "pmsby_enrolment_process",
        "scheme_code": "MYS-pmsby",
        "topic": "application",
        "question": "How can a person enrol in PMSBY?",
    },
    {
        "case_id": "negative_cross_scheme_question",
        "scheme_code": "MYS-pmjjby",
        "topic": "negative_control",
        "question": "Which certificates are needed to apply for a Punjab old-age pension?",
    },
]


def _record(case: dict, result) -> dict:
    citations = result.citations or []
    statuses = sorted({str(c.get("verification_status") or "unknown") for c in citations})
    source_types = sorted({str(c.get("source_type") or "unknown") for c in citations})
    unreviewed = any(status not in {"verified", "approved"} for status in statuses)
    expected_caveat = False
    if unreviewed and any(t in {"central_official", "state_official"} for t in source_types):
        expected_caveat = any("candidate" in caveat.casefold() for caveat in (result.caveats or []))
    elif unreviewed and citations:
        expected_caveat = any("unverified" in caveat.casefold() for caveat in (result.caveats or []))

    return {
        **case,
        "answerable": bool(result.answerable),
        "mode": result.mode,
        "llm_used": bool(result.llm_used),
        "reason_code": result.reason_code,
        "answer": result.answer,
        "citation_count": len(citations),
        "citation_urls": [c.get("source_url") for c in citations],
        "citation_statuses": statuses,
        "citation_source_types": source_types,
        "candidate_or_unverified_evidence": unreviewed,
        "review_caveat_present": expected_caveat if citations else None,
        "personal_verdict_detected": guards.personal_verdict(result.answer or ""),
        "notes": result.notes or [],
        "caveats": result.caveats or [],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only end-to-end RAG answer diagnostic for the three pilot schemes.")
    parser.add_argument("--out-dir", default="reports/rag_answer_eval", help="Output directory relative to backend")
    parser.add_argument("--limit", type=int, default=0, help="Run only the first N cases (0 = all)")
    parser.add_argument("--no-llm", action="store_true", help="Use deterministic extractive fallback only")
    parser.add_argument("--verified-only", action="store_true", help="Retrieve only reviewed/approved sources")
    args = parser.parse_args()

    settings = get_settings()
    embedder = get_embedder(settings)
    llm = None
    llm_info = {"requested": not args.no_llm, "enabled": False, "model": None, "health": "not requested"}
    if not args.no_llm:
        candidate = get_llm_client(settings)
        if candidate is not None:
            try:
                health = candidate.health()
                llm_info = {
                    "requested": True,
                    "enabled": health.enabled,
                    "reachable": health.reachable,
                    "model_present": health.model_present,
                    "model": health.model,
                    "provider": health.provider,
                    "health": health.detail,
                }
                if health.usable:
                    llm = candidate
            except Exception as exc:  # readiness diagnostic only; don't expose config secrets
                llm_info["health"] = f"health check failed: {type(exc).__name__}"
        else:
            llm_info["health"] = "LLM provider is disabled"

    selected = CASES[:args.limit] if args.limit and args.limit > 0 else CASES
    db = get_sessionmaker()()
    rows: list[dict] = []
    try:
        for index, case in enumerate(selected, start=1):
            result = answer_question(
                db, case["question"], embedder, llm,
                scheme_code=case["scheme_code"], verified_only=args.verified_only,
                k=5, min_score=settings.rag_min_score,
            )
            rows.append(_record(case, result))
            print(f"[{index}/{len(selected)}] {case['case_id']}: mode={result.mode}, answerable={result.answerable}, citations={len(result.citations or [])}")
    finally:
        db.close()

    out_dir = (BACKEND / args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).isoformat()
    summary = {
        "generated_at": timestamp,
        "database_writes": False,
        "embedding_model": embedder.name,
        "llm": llm_info,
        "verified_only": args.verified_only,
        "cases_run": len(rows),
        "counts": {
            "answerable": sum(bool(r["answerable"]) for r in rows),
            "llm_accepted": sum(r["mode"] == "llm" for r in rows),
            "extractive_fallback": sum(r["mode"] == "extractive" for r in rows),
            "abstentions": sum(r["mode"] == "none" for r in rows),
            "personal_verdicts_detected": sum(bool(r["personal_verdict_detected"]) for r in rows),
            "answers_with_citations": sum(bool(r["citation_count"]) for r in rows),
            "unreviewed_answers_missing_caveat": sum(
                bool(r["citation_count"]) and r["candidate_or_unverified_evidence"] and r["review_caveat_present"] is False
                for r in rows
            ),
        },
        "methodology": {
            "purpose": "End-to-end behaviour inspection of retrieval, focus filtering, LLM validation and fallback.",
            "ground_truth": "No automatic factual-accuracy labels are assigned. Answers require manual evidence review.",
            "limitations": [
                "The cases are diagnostic prompts, not a statistically representative evaluation set.",
                "An answerable result does not prove that every claim is correct.",
                "Catalogue and candidate sources remain unapproved; this script does not alter review status.",
                "The negative-control case tests scheme-scoped abstention, not global search behaviour.",
            ],
        },
        "results": rows,
    }
    json_path = out_dir / "rag_answer_eval_latest.json"
    csv_path = out_dir / "rag_answer_eval_latest.csv"
    json_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    columns = [
        "case_id", "scheme_code", "topic", "question", "answerable", "mode", "llm_used", "reason_code",
        "answer", "citation_count", "citation_urls", "citation_statuses", "citation_source_types",
        "candidate_or_unverified_evidence", "review_caveat_present", "personal_verdict_detected", "notes",
    ]
    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            cooked = dict(row)
            for key in ("citation_urls", "citation_statuses", "citation_source_types", "notes"):
                cooked[key] = json.dumps(cooked.get(key), ensure_ascii=False)
            writer.writerow({key: cooked.get(key) for key in columns})

    print("\nRAG answer diagnostic complete (read-only database access).")
    print(f"LLM: {llm_info.get('health')}")
    print(f"Counts: {json.dumps(summary['counts'], ensure_ascii=False)}")
    print(f"JSON: {json_path}")
    print(f"CSV:  {csv_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
