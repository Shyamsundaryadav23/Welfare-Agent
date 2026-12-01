#!/usr/bin/env python3
"""Read-only live evaluation of the Scheme Assistant against the selected 50 prompt bank.

This exercises the real database scheme resolver, query planner, scheme-scoped RAG,
answer validator and candidate-catalogue fallback. It does not persist chat messages,
modify profile data, update review status, or write to eligibility rules.

Examples (run from backend/ with the project venv active):
    python scripts/scheme_assistant_live_eval.py --one-per-scheme
    python scripts/scheme_assistant_live_eval.py --limit 10
    python scripts/scheme_assistant_live_eval.py
    python scripts/scheme_assistant_live_eval.py --one-per-scheme --no-llm

The full 200-prompt run can invoke the local LLM up to 200 times. Start with
--one-per-scheme to verify breadth before running the complete prompt bank.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _passage_audit_record(passage: Any) -> dict[str, Any]:
    """Serialize complete passage provenance and content for evaluation only."""
    record = dict(vars(passage))
    record["score"] = float(record["score"])
    return record


BACKEND = Path(__file__).resolve().parents[1]
PROJECT = BACKEND.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.agents.llm import get_llm_client
from app.chat.intents import Intent
from app.chat.query_intelligence import build_query_plan
from app.chat.schemes import resolve_schemes
from app.core.config import get_settings
from app.database.session import get_sessionmaker
from app.retrieval.embeddings import get_embedder


def load_prompts() -> list[dict[str, Any]]:
    path = PROJECT / "data/demo/scheme_assistant_demo_queries.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    rows = payload.get("queries", [])
    if not rows:
        raise SystemExit(f"Prompt bank is empty: {path}")
    return rows


def select_prompts(rows: list[dict[str, Any]], *, one_per_scheme: bool, limit: int,
                   scheme_codes: list[str] | None) -> list[dict[str, Any]]:
    selected = rows
    if scheme_codes:
        wanted = set(scheme_codes)
        selected = [row for row in selected if row.get("scheme_code") in wanted]
    if one_per_scheme:
        seen: set[str] = set()
        compact = []
        for row in selected:
            code = row.get("scheme_code")
            if code not in seen:
                compact.append(row)
                seen.add(code)
        selected = compact
    if limit > 0:
        selected = selected[:limit]
    return selected


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--one-per-scheme", action="store_true", help="run one prompt per selected scheme (up to 50)")
    parser.add_argument("--limit", type=int, default=0, help="run only the first N selected prompts (0 = all selected)")
    parser.add_argument("--scheme-code", action="append", default=[], help="restrict to a scheme code; repeatable, e.g. MYS-pm-kisan")
    parser.add_argument("--no-llm", action="store_true", help="disable model generation; test retrieval/extractive behaviour only")
    parser.add_argument("--out-dir", default="reports/scheme_assistant_live_eval", help="output directory relative to backend/")
    args = parser.parse_args()
    if args.limit < 0:
        parser.error("--limit must be zero or greater")

    try:
        # Import the orchestration service only after parsing --help; ChatService
        # depends on LangGraph through the existing agent workflow module.
        from app.chat.service import ChatService
    except ImportError as exc:
        print(f"ERROR: backend runtime dependencies are incomplete: {exc}", file=sys.stderr)
        print('Install the project backend extras with: uv pip install -e ".[test]"', file=sys.stderr)
        return 2

    settings = get_settings()
    embedder = get_embedder(settings)
    llm = None
    llm_status: dict[str, Any] = {"requested": not args.no_llm, "usable": False, "detail": "disabled by --no-llm" if args.no_llm else "not checked"}
    if not args.no_llm:
        candidate = get_llm_client(settings)
        if candidate is not None:
            try:
                health = candidate.health()
                llm_status = {
                    "requested": True,
                    "enabled": bool(health.enabled),
                    "reachable": bool(health.reachable),
                    "model_present": bool(health.model_present),
                    "usable": bool(health.usable),
                    "provider": health.provider,
                    "model": health.model,
                    "detail": health.detail,
                }
                if health.usable:
                    llm = candidate
            except Exception as exc:
                llm_status["detail"] = f"health check failed: {type(exc).__name__}"
        else:
            llm_status["detail"] = "configured LLM provider is disabled"

    all_prompts = load_prompts()
    selected = select_prompts(all_prompts, one_per_scheme=args.one_per_scheme,
                              limit=args.limit, scheme_codes=args.scheme_code)
    if not selected:
        parser.error("No prompts match the requested selection")

    db = get_sessionmaker()()
    service = ChatService.__new__(ChatService)
    service.db = db
    service.s = settings
    service.llm = llm
    service._embedder_factory = lambda: embedder

    # Instance-local instrumentation: no production service code is modified.
    evidence_capture: dict[str, Any] = {"answer_calls": [], "active_answer_call": None}
    original_answer_from_passages = service._answer_from_passages
    original_validated_answer = service._validated_answer

    def capture_validated_answer(system: str, user: str, msg: str, lang: str, passages: list) -> Any:
        call_record = {
            "prompt_passages": [_passage_audit_record(p) for p in passages],
            "model_input_user_message": user,
            "model_cited_numbers": [],
            "model_answerable": None,
            "validation_error": None,
        }
        active = evidence_capture.get("active_answer_call")
        if active is not None:
            active.setdefault("validated_calls", []).append(call_record)
        try:
            parsed = original_validated_answer(system, user, msg, lang, passages)
            call_record["model_cited_numbers"] = list(parsed.cited)
            call_record["model_answerable"] = bool(parsed.answerable)
            return parsed
        except Exception as exc:
            call_record["validation_error"] = f"{type(exc).__name__}: {str(exc)[:300]}"
            raise


    def capture_answer_from_passages(
        msg: str,
        lang: str,
        passages: list,
        basis: str,
        intent: str,
        history: list,
        *,
        topic_message: str | None = None,
    ) -> Any:
        call_record = {
            "evidence_basis": basis,
            "input_passages": [_passage_audit_record(p) for p in passages],
            "validated_calls": [],
            "answer_error": None,
        }
        evidence_capture["answer_calls"].append(call_record)
        previous = evidence_capture.get("active_answer_call")
        evidence_capture["active_answer_call"] = call_record

        try:
            return original_answer_from_passages(
                msg,
                lang,
                passages,
                basis,
                intent,
                history,
                topic_message=topic_message,
            )
        except Exception as exc:
            call_record["answer_error"] = (
                f"{type(exc).__name__}: {str(exc)[:300]}"
            )
            raise
        finally:
            evidence_capture["active_answer_call"] = previous


    service._answer_from_passages = capture_answer_from_passages
    service._validated_answer = capture_validated_answer

    results: list[dict[str, Any]] = []
    intent_counts: Counter[str] = Counter()
    answer_modes: Counter[str] = Counter()
    statuses: Counter[str] = Counter()
    failures = 0
    try:
        for index, item in enumerate(selected, start=1):
            question = str(item["question"])
            expected_code = str(item["scheme_code"])
            row: dict[str, Any] = {
                "case_id": item.get("case_id"),
                "scheme_code": expected_code,
                "question": question,
                "expected_scheme_code": expected_code,
            }
            try:
                named = resolve_schemes(db, question, settings)
                codes = [code for code, _name in named]
                plan = build_query_plan(question, named_schemes=len(named))
                row["resolved_scheme_codes"] = codes
                row["planned_intent"] = plan.intent.value if plan.intent else None
                row["planned_topics"] = list(plan.topics)
                if codes != [expected_code]:
                    row.update({"status": "scheme_resolution_failed", "answer_mode": "not_run",
                                "failure": f"Expected [{expected_code}], resolved {codes}"})
                    failures += 1
                    results.append(row)
                    print(f"[{index}/{len(selected)}] {expected_code}: RESOLUTION FAILED {codes}", flush=True)
                    continue
                if plan.intent is not Intent.SCHEME_INFO:
                    row.update({"status": "intent_mismatch", "answer_mode": "not_run",
                                "failure": f"Expected scheme_info, got {getattr(plan.intent, 'value', None)}"})
                    failures += 1
                    results.append(row)
                    print(f"[{index}/{len(selected)}] {expected_code}: INTENT MISMATCH", flush=True)
                    continue

                service._usage = {"calls": 0, "latency_ms": 0, "prompt_tokens": 0, "completion_tokens": 0}
                evidence_capture["answer_calls"] = []
                evidence_capture["active_answer_call"] = None
                reply = service._scheme_info(question, "en", named, None, [], False)
                llm_info = service.llm_info()
                citations = reply.citations or []
                mode = reply.meta.get("answer_mode", "unknown")
                row.update({
                    "status": reply.status,
                    "answer_mode": mode,
                    "answer": reply.text,
                    "citation_count": len(citations),
                    "citation_scheme_codes": sorted({str(c.get("scheme_code")) for c in citations if c.get("scheme_code")}),
                    "citation_statuses": sorted({str(c.get("verification_status") or "unknown") for c in citations}),
                    "citation_urls": sorted({str(c.get("source_url")) for c in citations if c.get("source_url")}),
                    "verification": reply.verification,
                    "caveats": reply.caveats or [],
                    "missing_facets_by_scheme": reply.meta.get("missing_facets_by_scheme", {}),
                    "llm": llm_info,
                    "error": reply.error,
                    "degraded": reply.degraded,
                    "evidence_audit": {
                        "answer_calls": evidence_capture["answer_calls"],
                        "final_reply_citations": citations,
                        "capture_note": (
                            "No answer-generation call was captured; the request may have abstained, "
                            "failed before answer generation, or returned an early routing response."
                            if not evidence_capture["answer_calls"] else None
                        ),
                    },
                })
                failure_statuses = {"no_evidence", "no_documents", "retrieval_unavailable", "invalid_model_response"}
                if not args.no_llm:
                    failure_statuses.add("provider_unavailable")
                if reply.status in failure_statuses:
                    failures += 1
                intent_counts[reply.intent] += 1
                answer_modes[mode] += 1
                statuses[reply.status] += 1
                print(f"[{index}/{len(selected)}] {expected_code}: status={reply.status}, mode={mode}, citations={len(citations)}, llm_used={llm_info['used']}", flush=True)
            except Exception as exc:
                failures += 1
                row.update({"status": "runtime_error", "answer_mode": "not_run",
                            "failure": f"{type(exc).__name__}: {str(exc)[:300]}"})
                print(f"[{index}/{len(selected)}] {expected_code}: ERROR {type(exc).__name__}", flush=True)
            results.append(row)
    finally:
        db.close()

    out_dir = (BACKEND / args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "database_writes": False,
        "conversation_messages_persisted": False,
        "profile_or_rule_changes": False,
        "embedding_model": embedder.name,
        "llm": llm_status,
        "selection": {"total_prompt_bank": len(all_prompts), "selected_prompts": len(selected),
                      "one_per_scheme": args.one_per_scheme, "limit": args.limit,
                      "scheme_codes": args.scheme_code},
        "counts": {"prompts": len(results), "runtime_or_resolution_failures": failures,
                   "intents": dict(intent_counts), "answer_modes": dict(answer_modes), "statuses": dict(statuses),
                   "answers_with_citations": sum(bool(row.get("citation_count")) for row in results),
                   "unreviewed_or_candidate_answers": sum(
                       any(status not in {"verified", "approved"} for status in row.get("citation_statuses", []))
                       for row in results
                   )},
        "methodology": {
            "purpose": "Live read-only check of selected-scheme resolution, scheme-scoped retrieval, catalogue fallback and answer modes.",
            "ground_truth": "No automatic factual-accuracy labels are assigned; review displayed answers and cited sources manually.",
            "limitations": [
                "This executes the scheme-information flow, not profile-specific eligibility or state-changing temporal flows.",
                "A successful response or citation count does not prove factual correctness.",
                "Candidate catalogue text remains unverified research material and cannot support an authoritative eligibility verdict.",
                "The prompt bank contains four prompts per selected scheme, not an exhaustive set of citizen phrasings.",
            ],
        },
        "results": results,
    }
    json_path = out_dir / "scheme_assistant_live_eval_latest.json"
    csv_path = out_dir / "scheme_assistant_live_eval_latest.csv"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    evidence_path = out_dir / "scheme_assistant_evidence_audit.json"
    evidence_report = {
        "generated_at": report["generated_at"],
        "read_only": True,
        "purpose": "Capture complete passage evidence at answer-pipeline, prompt-validation, model-citation and final-reply stages.",
        "stage_definitions": {
            "input_passages": "Complete passages supplied to _answer_from_passages.",
            "prompt_passages": "Complete passage objects supplied to _validated_answer after evidence filtering and token-budget selection.",
            "model_input_user_message": "Exact user-side prompt string passed to model validation, including the actual evidence block.",
            "model_cited_numbers": "Passage numbers returned by the validated model response; numbers refer to prompt_passages order.",
            "final_reply_citations": "Citation objects attached to the final Reply; these may differ by fallback path.",
        },
        "results": [
            {
                "case_id": row.get("case_id"),
                "scheme_code": row.get("scheme_code"),
                "question": row.get("question"),
                "status": row.get("status"),
                "answer_mode": row.get("answer_mode"),
                "evidence_audit": row.get("evidence_audit", {
                    "answer_calls": [],
                    "final_reply_citations": [],
                    "capture_note": "No answer-generation call was captured (for example, scheme resolution or intent failed before execution).",
                }),
            }
            for row in results
        ],
    }
    evidence_path.write_text(json.dumps(evidence_report, ensure_ascii=False, indent=2), encoding="utf-8")

    columns = ["case_id", "scheme_code", "question", "status", "answer_mode", "answer", "citation_count",
               "citation_scheme_codes", "citation_statuses", "citation_urls", "verification", "failure"]
    with csv_path.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        for row in results:
            writer.writerow({key: json.dumps(row.get(key), ensure_ascii=False) if isinstance(row.get(key), (list, dict)) else row.get(key)
                             for key in columns})
    print("\nLive Scheme Assistant evaluation complete (read-only database access; no chat persistence).")
    print(json.dumps(report["counts"], ensure_ascii=False, indent=2))
    print(f"JSON: {json_path}")
    print(f"CSV:  {csv_path}")
    print(f"Evidence audit: {evidence_path}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
