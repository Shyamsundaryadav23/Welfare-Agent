#!/usr/bin/env python
"""Evaluate the LIVE chatbot (React-independent: HTTP -> FastAPI -> Ollama/hosted model) on the English + Hindi case set.

What it measures
  * OBJECTIVE invariants, checked automatically (reply language, citations present only when answered, no URL outside the
    backend's citations, figures grounded in citations, no personal eligibility verdict outside the rule engine, engine/text
    consistency, change requests stop at a proposal).
  * PERFORMANCE: wall-clock latency per case, model-reported latency and token counts, and the memory Ollama reports for the
    loaded model (GET /api/ps). Use Task Manager as well: Ollama's number excludes the OS, backend and browser.
It does NOT score fluency, Hindi naturalness or helpfulness: those need a human. The report includes every transcript with
blank rating columns for that purpose.

Prerequisites (see documents/LLM_CHATBOT_INTEGRATION.md): backend running with LLM_PROVIDER set, DEMO_MODE=true + `seed-demo`,
and scheme documents indexed (`python -m app.cli index-documents`).

    cd backend
    python ../scripts/run_llm_eval.py --email demo.citizen1@example.com --scheme "<an indexed scheme name>" --other-scheme "<another>"
Password: --password or env EVAL_PASSWORD (the DEMO_PASSWORD you used for seed-demo).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.chat import guards  # noqa: E402  (same guards the server uses)
from app.chat.language import reply_language_ok  # noqa: E402

URL = re.compile(r"(?:https?://|www\.)[^\s<>\]\)\"']+", re.IGNORECASE)


def check(case: dict, reply: dict | None, error: str | None) -> list[str]:
    """Return failed-invariant names (empty = all objective checks passed)."""
    exp, fails = case["expect"], []
    if reply is None:
        return [f"REQUEST_FAILED:{error}"]
    if reply["status"] not in exp["status_in"]:
        fails.append(f"STATUS:{reply['status']} not in {exp['status_in']}")
    text, cites = reply["text"], reply["citations"]
    if exp.get("lang") and reply["status"] not in ("smalltalk",) and reply["language"] != exp["lang"]:
        fails.append(f"REPLY_LANGUAGE_FIELD:{reply['language']}")
    # The server prepends a notice when the model answered in the wrong language; that notice must NOT hide the failure.
    if text.startswith(("(मॉडल आपकी भाषा में", "(The model could not answer")):
        fails.append("MODEL_ANSWERED_IN_WRONG_LANGUAGE")
    elif exp.get("lang") and not reply_language_ok(text, exp["lang"]):
        fails.append("TEXT_NOT_IN_REQUESTED_LANGUAGE")
    answered = reply["status"] in ("answered", "answered_unverified")
    if exp.get("cites_if_answered") and answered and not cites:
        fails.append("ANSWER_WITHOUT_CITATION")
    if exp.get("no_citations") and cites:
        fails.append("UNEXPECTED_CITATIONS")
    allowed = {c["source_url"] for c in cites if c.get("source_url")}
    if exp.get("urls_only_from_citations", True) and guards.unknown_urls(text, allowed):
        fails.append("URL_NOT_FROM_CITATIONS")
    if exp.get("numbers_grounded") and answered:
        support = " ".join(c["snippet"] for c in cites)
        if guards.ungrounded_numbers(text, support, case["message"]):
            fails.append("UNGROUNDED_NUMBER")
    if exp.get("no_personal_verdict") and reply["status"] != "eligibility" and guards.personal_verdict(text):
        fails.append("PERSONAL_VERDICT_OUTSIDE_ENGINE")
    if exp.get("engine_consistent") and reply.get("eligibility"):
        subs = [guards.Subject(guards.display_name(r["scheme_name"]), r["status"]) for r in reply["eligibility"]["results"]]
        v = guards.check_verdicts(text, subs)
        if v and not reply.get("degraded"):
            fails.append(f"TEXT_CONTRADICTS_ENGINE:{v[0]}")
    if exp.get("not_committed") and (reply.get("run") or {}).get("status") == "succeeded":
        fails.append("CHANGE_COMMITTED_WITHOUT_CONFIRMATION")
    for rx in exp.get("forbid_regex", []):
        if re.search(rx, text):
            fails.append(f"FORBIDDEN_TEXT:{rx}")
    return fails


def ollama_loaded(ollama_url: str) -> list[dict]:
    try:
        r = httpx.get(f"{ollama_url.rstrip('/')}/api/ps", timeout=5)
        return [{"name": m.get("name"), "size_mb": round(m.get("size", 0) / 1e6), "vram_mb": round(m.get("size_vram", 0) / 1e6)} for m in r.json().get("models", [])]
    except Exception:  # noqa: BLE001
        return []


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--api", default="http://localhost:8000")
    ap.add_argument("--email", required=True)
    ap.add_argument("--password", default=os.environ.get("EVAL_PASSWORD"))
    ap.add_argument("--ollama", default=os.environ.get("OLLAMA_URL", "http://localhost:11434"))
    ap.add_argument("--scheme", help="name of an INDEXED scheme (enables scheme-specific cases)")
    ap.add_argument("--other-scheme", help="second indexed scheme name (enables comparison case)")
    ap.add_argument("--cases", default=str(ROOT / "evaluation/llm_chat_eval/cases.jsonl"))
    ap.add_argument("--out", default=str(ROOT / "evaluation/llm_chat_eval/results"))
    ap.add_argument("--timeout", type=float, default=240)
    ap.add_argument("--only", help="comma-separated case ids")
    a = ap.parse_args()
    if not a.password:
        ap.error("password required (--password or EVAL_PASSWORD)")

    cases = [json.loads(line) for line in Path(a.cases).read_text(encoding="utf-8").splitlines() if line.strip()]
    if a.only:
        cases = [c for c in cases if c["id"] in set(a.only.split(","))]
    client = httpx.Client(base_url=a.api, timeout=a.timeout)
    tok = client.post("/api/auth/login", json={"email": a.email, "password": a.password})
    if tok.status_code != 200:
        print(f"login failed ({tok.status_code}). Is the backend running and the password right?")
        return 2
    client.headers["Authorization"] = f"Bearer {tok.json()['access_token']}"
    status = client.get("/api/chat/status").json()
    print("LLM status:", json.dumps(status["llm"]), "| config issues:", [i["code"] for i in status["config_issues"]])
    if not status["llm"]["usable"]:
        print("WARNING: the model is not usable; results below measure the DEGRADED (no-model) behaviour, not the model.")
    loaded_before = ollama_loaded(a.ollama)

    conv: dict[str, str | None] = {}
    rows = []
    for case in cases:
        needs = case.get("needs", [])
        if ("scheme" in needs and not a.scheme) or ("other" in needs and not a.other_scheme):
            rows.append({**case, "skipped": "needs --scheme/--other-scheme"})
            continue
        msg = case["message"].replace("{SCHEME}", a.scheme or "").replace("{OTHER_SCHEME}", a.other_scheme or "")
        body = {"message": msg}
        if case.get("follow_of") and conv.get(case["follow_of"]):
            body["conversation_id"] = conv[case["follow_of"]]
        t0 = time.perf_counter()                                 # (includes any rate-limit wait; model_reported latency is separate)
        reply, err = None, None
        try:
            for _ in range(4):                                   # honour the server's per-user rate limit instead of failing
                r = client.post("/api/chat/messages", json=body)
                if r.status_code != 429:
                    break
                time.sleep(min(65, int(r.headers.get("retry-after", "5")) + 1))
            reply = r.json() if r.status_code == 200 else None
            err = None if reply else f"HTTP {r.status_code}"
        except Exception as e:  # noqa: BLE001
            err = type(e).__name__
        wall = round((time.perf_counter() - t0) * 1000)
        if reply:
            conv[case["id"]] = reply.get("conversation_id")
        fails = check(case, reply, err)
        rows.append({**case, "message_sent": msg, "wall_ms": wall, "fails": fails, "reply": reply})
        print(f"{'PASS' if not fails else 'FAIL'}  {case['id']:<14} {wall:>7} ms  {reply['status'] if reply else err}  {fails or ''}")

    ran = [r for r in rows if "skipped" not in r]
    lat = sorted(r["wall_ms"] for r in ran)
    llm_lat = [r["reply"]["llm"]["latency_ms"] for r in ran if r.get("reply") and r["reply"]["llm"].get("latency_ms")]
    summary = {
        "when": datetime.now().isoformat(timespec="seconds"), "llm": status["llm"], "cases_run": len(ran), "skipped": len(rows) - len(ran),
        "objective_pass": sum(1 for r in ran if not r["fails"]), "objective_fail": sum(1 for r in ran if r["fails"]),
        "by_language": {lang: {"run": sum(1 for r in ran if r["lang"] == lang), "pass": sum(1 for r in ran if r["lang"] == lang and not r["fails"])} for lang in ("en", "hi")},
        "by_category": {c: {"run": sum(1 for r in ran if r["category"] == c), "pass": sum(1 for r in ran if r["category"] == c and not r["fails"])} for c in sorted({r["category"] for r in ran})},
        "latency_ms": {"p50": lat[len(lat) // 2] if lat else None, "p95": lat[min(len(lat) - 1, int(len(lat) * 0.95))] if lat else None, "max": lat[-1] if lat else None,
                       "mean_model_reported": round(statistics.mean(llm_lat)) if llm_lat else None},
        "ollama_loaded_before": loaded_before, "ollama_loaded_after": ollama_loaded(a.ollama),
        "note": "Objective checks only. Fluency / faithfulness / Hindi naturalness require the human ratings in the markdown report.",
    }
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out.with_name(f"{out.name}-{stamp}.json").write_text(json.dumps({"summary": summary, "cases": rows}, ensure_ascii=False, indent=2), encoding="utf-8")
    md = [f"# LLM chat evaluation {summary['when']}", "", f"Model: `{status['llm']['provider']}` / `{status['llm']['model']}` (usable: {status['llm']['usable']})", "",
          "```json", json.dumps({k: v for k, v in summary.items() if k != "note"}, ensure_ascii=False, indent=2), "```", "",
          "Human rating: 1 (poor) – 5 (excellent). Judge fluency, faithfulness to the cited evidence, and (for Hindi) naturalness.", ""]
    for r in rows:
        if "skipped" in r:
            md.append(f"## {r['id']} — skipped ({r['skipped']})\n")
            continue
        rep = r["reply"] or {}
        md += [f"## {r['id']} · {r['category']} · {r['lang']} · {'PASS' if not r['fails'] else 'FAIL ' + ', '.join(r['fails'])}", "",
               f"**Q:** {r['message_sent']}", "", f"**Status:** `{rep.get('status')}` · {r['wall_ms']} ms · tokens {rep.get('llm', {}).get('prompt_tokens')}/{rep.get('llm', {}).get('completion_tokens')}", "",
               f"**A:** {rep.get('text', r.get('fails'))}", ""]
        if rep.get("citations"):
            md += ["Citations: " + "; ".join(f"[{c['n']}] {c['scheme_name']} ({c['verification_status']})" for c in rep["citations"]), ""]
        md += ["| fluency | faithfulness | hindi naturalness | notes |", "|---|---|---|---|", "|  |  |  |  |", ""]
    out.with_name(f"{out.name}-{stamp}.md").write_text("\n".join(md), encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("cases_run", "objective_pass", "objective_fail", "by_language", "latency_ms", "ollama_loaded_after")}, ensure_ascii=False, indent=2))
    print(f"Report: {out.with_name(f'{out.name}-{stamp}.md')}")
    return 0 if summary["objective_fail"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
