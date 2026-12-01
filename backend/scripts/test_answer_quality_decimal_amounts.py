#!/usr/bin/env python3
"""Focused regression checks for whole-lakh values formatted with decimal precision."""
from __future__ import annotations
import sys
from pathlib import Path
from types import SimpleNamespace

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
from app.retrieval.answer_quality import targeted_response


def passage(code, name, content, source_id="src"):
    return SimpleNamespace(scheme_code=code, scheme_name=name, document_title=name,
                           content=content, source_id=source_id, char_start=0)


def main():
    cases = []
    pmjjby = passage("MYS-pmjjby", "Pradhan Mantri Jeevan Jyoti Bima Yojana",
        "Rs. 2.00 Lakh is payable on subscriber death. The benefit is payable to the nominee. "
        "Insurance cover shall not be available for death (other than due to accident) occurring during the first 30 days from enrolment (lien period); no claim would be admissible for such death.")
    result = targeted_response("What is the PMJJBY death benefit and who receives it?", [pmjjby])
    cases.append(("PMJJBY handler recognizes Rs. 2.00 Lakh and retains first-30-day qualification",
                  bool(result and "Rs. 2.00 lakh" in result[0] and "first 30 days" in result[0] and "nominee" in result[0].casefold())))
    pmsby = passage("MYS-pmsby", "Pradhan Mantri Suraksha Bima Yojana",
        "Table of Benefits: death of insured Rs. 2.00 Lakh. "
        "Total and irrecoverable loss of both eyes Rs. 2.00 Lakh. "
        "Total and irrecoverable loss of sight of one eye or loss of use of one hand or foot Rs. 1.00 Lakh.")
    result = targeted_response("What benefits are available under PMSBY for accidental death and disability?", [pmsby])
    cases.append(("PMSBY handler recognizes all three decimal-formatted benefit rows",
                  bool(result and "death — Rs. 2.00 lakh" in result[0] and "Rs. 1.00 lakh" in result[0])))
    partial_missing = passage("MYS-pmsby", "Pradhan Mantri Suraksha Bima Yojana",
        "Table of Benefits: death of insured Rs. 2.00 Lakh. Total and irrecoverable loss of both eyes Rs. 2.00 Lakh.")
    result = targeted_response("What benefits are available under PMSBY for accidental death and disability?", [partial_missing])
    cases.append(("PMSBY handler refuses incomplete three-row table", result is None))
    for name, passed in cases:
        if not passed:
            raise AssertionError(name)
        print(f"PASS: {name}")
    print(f"\nDecimal-format regression checks: {len(cases)}/{len(cases)} passed.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
