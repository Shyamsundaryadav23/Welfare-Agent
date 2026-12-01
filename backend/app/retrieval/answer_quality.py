"""Deterministic, evidence-triggered answer handling for high-risk welfare FAQs.

This module never fetches sources or changes review state. It builds an answer only
when the retrieved text contains the exact evidence patterns required by the case.
"""
from __future__ import annotations

import re
from typing import Any

_URL_RE = re.compile(r"https?://[^\s<>\]\)\"']+", re.IGNORECASE)
_NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")


def extract_urls(text: str) -> set[str]:
    """Extract literal URLs from evidence text, trimming sentence punctuation only."""
    out: set[str] = set()
    for match in _URL_RE.finditer(text or ""):
        value = match.group(0).rstrip(".,;:!?)\"'")
        if value:
            out.add(value)
    return out


def _sentences(text: str) -> list[str]:
    # Keep Rs. intact; preserve newline/table row boundaries.
    return [s.strip() for s in re.split(r"(?<![Rr][Ss]\.)(?<=[.!?])\s+|\n+", text or "") if s.strip()]


def _scheme_text(passages: list[Any]) -> str:
    return " ".join(
        " ".join(str(getattr(p, field, "") or "") for field in ("scheme_code", "scheme_name", "document_title"))
        for p in passages
    ).casefold()


def _source_lakh_amount(text: str, integer_amount: str, default: str) -> str:
    """Preserve the exact source numeral (including .00) for lakh-denominated amounts."""
    pattern = re.compile(
        rf"(?:(?:rs\.?\s*|₹\s*))?{re.escape(integer_amount)}(?:\.0+)?\s*lakh\b",
        re.IGNORECASE,
    )
    match = pattern.search(text or "")
    if not match:
        return default
    # Preserve currency marker and decimal precision; only normalize unit casing.
    return re.sub(r"\blakh\b", "lakh", match.group(0).strip(), flags=re.IGNORECASE)


def _pmjjby_exception_sentences(passages: list[Any]) -> list[tuple[int, str]]:
    results: list[tuple[int, str]] = []
    for i, passage in enumerate(passages):
        for sentence in _sentences(getattr(passage, "content", "")):
            has_first_period = bool(re.search(r"\bfirst\s+30\s+days?\b|\b30[- ]day\b|\blien\s+period\b", sentence, re.I))
            has_accident_scope = bool(re.search(
                r"\b(?:other than|except(?: for)?|excluding)\s+(?:due\s+to\s+)?accident\b|"
                r"\bdue to any cause other than accident\b",
                sentence, re.I,
            ))
            has_noncoverage = bool(re.search(
                r"\b(?:not be available|not available|no claim|not admissible|not covered|no coverage)\b",
                sentence, re.I,
            ))
            if has_first_period and has_accident_scope and has_noncoverage:
                results.append((i, sentence))
    return results


def contradicts_accident_exception(answer: str, evidence: str, question: str) -> bool:
    """Detect an answer that reverses the PMJJBY first-30-day accidental-death exception."""
    q = (question or "").casefold()
    if not re.search(r"\baccident(?:al)?\b", q) or not re.search(r"\b(?:lien|waiting|first\s+30|30[- ]day)\b", q):
        return False
    source_scope = bool(re.search(
        r"\b(?:other than|except(?: for)?|excluding)\s+(?:due\s+to\s+)?accident\b|"
        r"\bdue to any cause other than accident\b",
        evidence or "", re.I,
    )) and bool(re.search(r"\bfirst\s+30\s+days?\b|\b30[- ]day\b|\blien\s+period\b", evidence or "", re.I))
    if not source_scope:
        return False
    a = (answer or "").casefold()
    # These are explicit polarity reversals, including the exact failure observed in the run.
    incorrect_patterns = (
        r"\b(?:yes|the answer is yes)\b.{0,120}\b(?:lien|waiting|first\s+30|30[- ]day)\b.{0,140}\b(?:appl(?:y|ies)|applies|remain|continues?)\b.{0,120}\baccident(?:al)?\b",
        r"\b(?:lien|waiting|first\s+30|30[- ]day)\b.{0,120}\bappl(?:y|ies)\b.{0,120}\beven\s+(?:if|when)\b.{0,80}\baccident(?:al)?\b",
        r"\baccidental\s+death\b.{0,90}\b(?:not covered|excluded|no claim|not admissible|no benefit)\b",
        r"\bno claim\b.{0,100}\baccidental\s+death\b",
    )
    if any(re.search(pattern, a, re.I | re.S) for pattern in incorrect_patterns):
        return True
    return False


def _make_pmjjby_answer(question: str, passages: list[Any]) -> tuple[str, list[int], str] | None:
    scheme_text = _scheme_text(passages)
    if not ("pmjjby" in scheme_text or "pradhan mantri jeevan jyoti" in scheme_text):
        return None
    exceptions = _pmjjby_exception_sentences(passages)
    q = (question or "").casefold()
    # Detect explicit non-accidental wording before the general accident token. The
    # hyphen in "non-accidental" creates a word boundary, so a plain accident regex
    # incorrectly classified it as an accidental-death query in the previous version.
    non_accidental_case = bool(re.search(
        r"\bnon[- ]?accident(?:al)?\b|\bnot\s+due\s+to\s+accident\b|"
        r"\bother than\s+(?:being\s+)?due\s+to\s+accident\b|"
        r"\bnonaccidental\b|"
        r"\b(?:illness|disease|sickness|natural causes?|medical causes?)\b.{0,70}\b(?:rather than|instead of|not|other than)\b.{0,30}\baccident\b|"
        r"\baccident\b.{0,50}\b(?:rather than|instead of|not)\b.{0,40}\b(?:illness|disease|sickness|natural causes?)\b",
        q,
    ))
    accidental_case = (not non_accidental_case) and bool(re.search(r"\baccident(?:al)?\b", q))
    first_period_question = bool(re.search(
        r"\b(?:lien|waiting|first\s+30|30[- ]day|\d+\s+days?)\b", q
    ))
    exception_case = (non_accidental_case or accidental_case) and first_period_question
    if exception_case and not exceptions:
        return None
    if exception_case:
        chosen = exceptions[:2]
        used = [i for i, _ in chosen]
        days = re.search(r"\b(\d[\d,]*)\s+days?\b", q)
        if non_accidental_case:
            answer = (
                "For a death from a cause other than accident during the first 30 days after enrolment, "
                "the cited PMJJBY clause says insurance cover is not available under the lien-period exclusion. "
                "That non-accidental death falls within the stated first-30-day exclusion. "
                "This explains the cited exclusion only; it is not an insurer's claim decision."
            )
            note = "Deterministic answer: distinguished an explicitly non-accidental death from the accident exception."
        else:
            scenario = bool(days and re.search(r"\b(?:road\s+)?accident\b", q))
            if scenario:
                day_text = days.group(0)
                answer = (
                    f"In the scenario you gave, the road accident happened {day_text} after enrolment. "
                    "The cited PMJJBY wording makes the first-30-day non-coverage rule apply to deaths other than those due to accident. "
                    "An accidental death is therefore outside that specific lien-period exclusion. "
                    "This does not guarantee claim payment; the insurer must still verify the remaining policy and claim conditions."
                )
                note = "Deterministic scenario answer: repeated the user's stated timing and applied only the cited accident exception; no claim approval is implied."
            else:
                answer = (
                    "No. The cited PMJJBY clause limits the first-30-day non-coverage to deaths other than those due to accident. "
                    "Accidental death is outside that specific lien-period exclusion. "
                    "This does not by itself confirm claim approval; other policy and claim conditions still apply."
                )
                note = "Deterministic answer: applied the explicit accident exception in the retrieved source."
        return answer, used, note

    asks_death_benefit = bool(re.search(r"\b(?:death\s+benefit|benefit\s+on\s+death|life\s+cover|insurance\s+cover|cover\s+on\s+death)\b", q))
    if asks_death_benefit:
        payout: list[tuple[int, str]] = []
        nominee: list[tuple[int, str]] = []
        for i, passage in enumerate(passages):
            for sentence in _sentences(getattr(passage, "content", "")):
                if re.search(r"(?:rs\.?\s*|₹\s*)?\b2(?:\.0+)?\s*lakh\b", sentence, re.I) and re.search(r"\bdeath\b", sentence, re.I) and re.search(r"\bpayable\b|\bcover\b", sentence, re.I):
                    payout.append((i, sentence))
                if re.search(r"\bnominee\b", sentence, re.I) and re.search(r"\bpayable\b|\bbenefit\b|\bdeath\b", sentence, re.I):
                    nominee.append((i, sentence))
        if payout and nominee:
            selected = [payout[0], nominee[0]]
            payout_amount = _source_lakh_amount(payout[0][1], "2", "2 lakh")
            if exceptions:
                selected.append(exceptions[0])
                answer = (
                    f"The retrieved PMJJBY source states that {payout_amount} is payable on the subscriber's death and that the benefit is payable to the nominee. "
                    "It also qualifies the cover: during the first 30 days after enrolment, the lien-period exclusion applies to deaths other than those due to accident. "
                    "So the general death-cover statement should not be read as a blanket first-30-day exclusion."
                )
                note = "Deterministic death-benefit answer includes the retrieved first-30-day exception."
            else:
                answer = (
                    f"The retrieved PMJJBY source states that {payout_amount} is payable on the subscriber's death and that the benefit is payable to the nominee. "
                    "However, the passages retrieved for this question do not include the first-30-day lien-period clause. "
                    "This answer therefore does not resolve how that exception affects a death during the initial 30 days."
                )
                note = "Deterministic death-benefit answer explicitly flags that the first-30-day exception was not present in the retrieved passages."
            used = list(dict.fromkeys(i for i, _ in selected))
            return answer, used, note
    return None



def _make_pmsby_benefit_answer(question: str, passages: list[Any]) -> tuple[str, list[int], str] | None:
    """Answer the PMSBY benefit table only when all three row amounts are explicit.

    Requires a coherent table passage with death, total-disability and partial-disability
    rows and their respective amounts. It intentionally abstains on incomplete excerpts.
    """
    scheme_text = _scheme_text(passages)
    if not ("pmsby" in scheme_text or "pradhan mantri suraksha bima" in scheme_text):
        return None
    q = (question or "").casefold()
    if not (re.search(r"\b(?:benefit|benefits|cover|coverage|compensation|sum insured)\b", q)
            and re.search(r"\b(?:death|disabilit|accident)\w*\b", q)):
        return None

    death_row = re.compile(
        r"\bdeath\b.{0,180}?(?P<amount>(?:rs\.?\s*|₹\s*)2(?:\.0+)?\s*lakh)\b", re.I | re.S
    )
    total_row = re.compile(
        r"\btotal and irrecoverable loss of both eyes\b.{0,260}?(?P<amount>(?:rs\.?\s*|₹\s*)2(?:\.0+)?\s*lakh)\b",
        re.I | re.S,
    )
    partial_row = re.compile(
        r"\btotal and irrecoverable loss of sight of one eye\s+or\s+loss of use of one hand or foot\b"
        r".{0,180}?(?P<amount>(?:rs\.?\s*|₹\s*)1(?:\.0+)?\s*lakh)\b",
        re.I | re.S,
    )
    # Catalogue/RAG chunking may split adjacent rows. Reassemble chunks per source in
    # their source-character order, but never combine separate sources to manufacture a table.
    source_groups: dict[str, list[tuple[int, Any]]] = {}
    for i, passage in enumerate(passages):
        source_id = str(getattr(passage, "source_id", "") or f"passage-{i}")
        source_groups.setdefault(source_id, []).append((i, passage))
    for group in source_groups.values():
        group.sort(key=lambda item: (getattr(item[1], "char_start", None) is None,
                                     getattr(item[1], "char_start", 0) or 0))
        text = " ".join(re.sub(r"\s+", " ", getattr(p, "content", "") or "") for _, p in group)
        table_start = re.search(r"table of benefits", text, re.I)
        if table_start:
            text = text[table_start.end():]
        death_match = death_row.search(text)
        total_match = total_row.search(text)
        partial_match = partial_row.search(text)
        if death_match and total_match and partial_match:
            death_amount = re.sub(r"\blakh\b", "lakh", death_match.group("amount"), flags=re.I)
            total_amount = re.sub(r"\blakh\b", "lakh", total_match.group("amount"), flags=re.I)
            partial_amount = re.sub(r"\blakh\b", "lakh", partial_match.group("amount"), flags=re.I)
            answer = (
                f"The retrieved PMSBY benefit table states: accidental death — {death_amount}; "
                f"total and irrecoverable loss of both eyes or loss of use of both hands or feet — {total_amount}; "
                f"and total and irrecoverable loss of sight of one eye or loss of use of one hand or foot — {partial_amount}. "
                "The scheme covers death or disability due to accident, subject to the scheme's documentary and claim conditions."
            )
            note = "Deterministic PMSBY benefit answer: all three benefit amounts and their corresponding rows were found within retrieved chunks from one source."
            return answer, [i for i, _ in group], note
    return None

def _make_apy_aadhaar_answer(question: str, passages: list[Any]) -> tuple[str, list[int], str] | None:
    scheme_text = _scheme_text(passages)
    if "atal pension" not in scheme_text:
        return None
    q = (question or "").casefold()
    if not (re.search(r"\baadhaar\b|\baadhar\b", q) and re.search(r"\b(?:mandatory|compulsory|enrol|enrollment|enrolment|later|submit|provide)\b", q)):
        return None

    optional: list[tuple[int, str]] = []
    later: list[tuple[int, str]] = []
    authentication: list[tuple[int, str]] = []
    for i, passage in enumerate(passages):
        for sentence in _sentences(getattr(passage, "content", "")):
            low = sentence.casefold()
            if "aadhaar" not in low and "aadhar" not in low:
                continue
            if re.search(r"\b(?:desirable\s*\(\s*not mandatory\s*\)|not mandatory|not compulsory)\b", low):
                optional.append((i, sentence))
            if re.search(r"\bsubmitted\b", low) and re.search(r"\bdue course\b", low):
                later.append((i, sentence))
            if (re.search(r"\bfurnish\b.{0,100}\bproof\b.{0,80}\baadhaar\b", low)
                or ("aadhaar authentication" in low and re.search(r"\bundergo\b|\bauthentication\b", low))):
                authentication.append((i, sentence))
    if not optional or not later:
        return None
    # Include the authentication clause if that passage is available, to preserve the distinction.
    selected = [optional[0], later[0]]
    if authentication:
        selected.append(authentication[0])
    used = list(dict.fromkeys(i for i, _ in selected))
    answer = (
        "The APY FAQ describes providing Aadhaar at enrolment for identification as desirable, not mandatory. "
        f'The FAQ states: "{later[0][1]}" ' + ("The same FAQ also states that an eligible individual must furnish proof of Aadhaar possession or undergo Aadhaar authentication; "
        "the later-submission wording should not be read as removing that stated authentication requirement." if authentication else "")
    ).strip()
    note = "Deterministic APY Aadhaar explanation preserves the source's separate enrolment-time and authentication/later-submission statements."
    return answer, used, note


def targeted_response(question: str, passages: list[Any]) -> tuple[str, list[int], str] | None:
    """Return a conservative source-triggered answer for high-risk known patterns."""
    if not passages:
        return None
    # Prioritize the accidental-death/lien-period interpretation before general benefits.
    pmjjby = _make_pmjjby_answer(question, passages)
    if pmjjby:
        return pmjjby
    pmsby = _make_pmsby_benefit_answer(question, passages)
    if pmsby:
        return pmsby
    return _make_apy_aadhaar_answer(question, passages)
