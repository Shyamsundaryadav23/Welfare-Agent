#!/usr/bin/env python3
"""Offline evidence-triggered answer-quality regression checks for RC6."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.retrieval.answer_quality import contradicts_accident_exception, targeted_response


def p(content: str, code: str = "MYS-pmjjby", name: str = "Pradhan Mantri Jeevan Jyoti Bima Yojana", *, source_id: str = "src", start: int = 0):
    return SimpleNamespace(
        scheme_code=code,
        scheme_name=name,
        document_title=name,
        content=content,
        source_id=source_id,
        char_start=start,
    )


def main() -> int:
    checks: list[str] = []

    def check(label: str, ok: bool) -> None:
        if not ok:
            raise AssertionError(label)
        checks.append(label)
        print(f"PASS: {label}")

    lien = p(
        "However, insurance cover shall not be available for death (other than due to accident) "
        "occurring during the first 30 days from the date of enrolment into the scheme (lien period), "
        "and no claim would be admissible for death other than due to accident during that period."
    )
    question_accident = "Does the 30-day waiting period apply even if someone dies in an accident?"
    wrong_answer = "Yes, the waiting period applies even if death occurs due to accidental death."
    right_answer = "No. The first-30-day exclusion applies to deaths other than those due to accident."
    check("detects the observed accident-polarity reversal", contradicts_accident_exception(wrong_answer, lien.content, question_accident))
    check("does not reject correct accident-exception wording", not contradicts_accident_exception(right_answer, lien.content, question_accident))

    accident = targeted_response(question_accident, [lien])
    check("creates concise accident-exception answer from source evidence", bool(
        accident and "outside that specific lien-period exclusion" in accident[0] and accident[1] == [0]
    ))

    day10 = targeted_response(
        "Someone enrolled in PMJJBY dies in a road accident just 10 days after joining. Can their nominee claim?",
        [lien],
    )
    check("reuses user-provided 10-day scenario without inventing policy numbers", bool(
        day10 and "10 days" in day10[0] and "does not guarantee claim payment" in day10[0]
    ))

    payout = p(
        "Rs. 2.00 Lakh is payable on a subscriber's death due to any cause. "
        "The benefit is payable only to the nominee of the insured on death. "
        "However, insurance cover shall not be available for death (other than due to accident) occurring during the first 30 days from the date of enrolment (lien period), and no claim would be admissible for such death."
    )
    death = targeted_response("What is the PMJJBY death benefit and who receives it?", [payout])
    check("death-benefit answer includes Rs.2 lakh, nominee and first-30-day exception", bool(
        death and "Rs. 2.00 lakh" in death[0] and "nominee" in death[0].casefold() and "first 30 days" in death[0]
    ))

    payout_without_lien = p(
        "Rs. 2.00 Lakh is payable on a subscriber's death due to any cause. "
        "The benefit is payable only to the nominee of the insured on death."
    )
    cautious = targeted_response("What is the PMJJBY death benefit and who receives it?", [payout_without_lien])
    check("PMJJBY benefit flags when lien-period evidence was not retrieved", bool(
        cautious and "do not include the first-30-day lien-period clause" in cautious[0]
    ))

    apy = p(
        "Hence, it is desirable (not mandatory) to provide Aadhaar Number for proper identification of the subscriber at the time of enrolment. "
        "However, Aadhaar details are to be submitted in due course of time, if not submitted at the time of enrolment. "
        "Eligible individuals must furnish proof of possession of Aadhaar number or undergo enrolment under Aadhaar authentication.",
        code="MYS-apy", name="Atal Pension Yojana",
    )
    aadhaar = targeted_response("Is Aadhaar mandatory for joining APY or can I submit it later?", [apy])
    check("APY Aadhaar answer preserves enrolment and later-submission distinction", bool(
        aadhaar and "desirable, not mandatory" in aadhaar[0] and "due course" in aadhaar[0] and "authentication" in aadhaar[0]
    ))

    check("extracts inline official URLs from cited evidence", "https://example.gov.in/form" in __import__(
        "app.retrieval.answer_quality", fromlist=["extract_urls"]
    ).extract_urls("Download: https://example.gov.in/form.") )

    check("does not invent accident exception when lien evidence is absent", targeted_response(
        question_accident,
        [p("The annual premium is Rs. 436.")],
    ) is None)

    illness = targeted_response(
        "What if the person dies because of an illness rather than an accident during the first 30 days?",
        [lien],
    )
    check("illness rather than accident is treated as the non-accidental exclusion", bool(
        illness and "other than accident" in illness[0] and "falls within the stated first-30-day exclusion" in illness[0]
    ))

    pmsby = p(
        "Table of Benefits: On death of the insured person: Rs. 2.00 Lakh. "
        "On total and irrecoverable loss of both eyes or loss of use of both hands or feet: Rs. 2.00 Lakh. "
        "On total and irrecoverable loss of sight of one eye or loss of use of one hand or foot: Rs. 1.00 Lakh.",
        code="MYS-pmsby", name="Pradhan Mantri Suraksha Bima Yojana", source_id="pmsby-source",
    )
    benefits = targeted_response("What benefits are available under PMSBY for accidental death and disability?", [pmsby])
    check("PMSBY answer states all three decimal-formatted benefit amounts", bool(
        benefits and "death — Rs. 2.00 lakh" in benefits[0] and "both eyes" in benefits[0] and "Rs. 1.00 lakh" in benefits[0]
    ))

    incomplete = p(
        "Table of Benefits: On death of the insured person: Rs. 2.00 Lakh. "
        "On total and irrecoverable loss of both eyes or loss of use of both hands or feet: Rs. 2.00 Lakh.",
        code="MYS-pmsby", name="Pradhan Mantri Suraksha Bima Yojana", source_id="pmsby-incomplete",
    )
    check("PMSBY handler abstains when partial-disability row is missing", targeted_response(
        "What benefits are available under PMSBY for accidental death and disability?", [incomplete]
    ) is None)

    print(f"\nRAG answer-quality smoke complete: {len(checks)}/{len(checks)} checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
