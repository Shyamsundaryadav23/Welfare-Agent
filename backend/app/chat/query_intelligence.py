"""Generalized welfare-domain query understanding and planning.

This is a bounded interpretation layer, not an autonomous agent. It extracts supported
facets, detects clear intents and creates a compact execution plan. Ambiguous input is
left to ChatService's existing enumerated LLM classifier; all writes and eligibility
outcomes remain behind authenticated tools and deterministic workflows.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from app.chat.intents import Intent, classify, correct_common_query_typos, topics_of
from app.chat.schemes import refers_to_previous


@dataclass(frozen=True)
class QueryPlan:
    intent: Intent | None
    topics: tuple[str, ...]
    subquestions: tuple[str, ...]
    is_multi_part: bool
    is_follow_up: bool
    mentions_profile: bool
    requests_discovery: bool
    multi_intents: tuple[str, ...] = ()
    planner: str = "deterministic+enumerated-fallback"


def split_subquestions(text: str, *, max_parts: int = 5) -> tuple[str, ...]:
    """Split only on clear question boundaries; ordinary sentences stay intact."""
    raw = re.split(r"[?？;\n]+", text or "")
    parts = [re.sub(r"\s+", " ", p).strip(" .,!।") for p in raw]
    return tuple(p for p in parts if len(p) >= 8)[:max_parts]



def is_aadhaar_requirement_question(message: str) -> bool:
    """Recognize targeted Aadhaar mandatory/submission questions."""
    return bool(
        re.search(r"\b(?:aadhaar|aadhar|uidai)\b", message, re.IGNORECASE)
        and re.search(r"\b(?:mandatory|compulsory|required|need|must|submit|submitted|later|provide|furnish)\b", message, re.IGNORECASE)
    )


def passages_support_aadhaar_requirement(passages) -> bool:
    """Require direct evidence for both Aadhaar requirement and later submission.

    The passage type is intentionally duck-typed so this pure helper does not
    import the database/retrieval service layer.
    """
    sentences = [
        part.strip()
        for passage in passages
        for part in re.split(r"(?<=[.!?])\s+|\n+", getattr(passage, "content", ""))
        if part.strip()
    ]
    aadhaar = r"\b(?:aadhaar|aadhar|uidai)\b"
    mandatory = r"\b(?:mandatory|compulsory|required|not required|optional|not mandatory|not compulsory)\b"
    later_submission = r"\b(?:submit(?:ted|ting)?|provide|furnish|due course|later|subsequently)\b"
    has_mandatory = any(
        re.search(aadhaar, sentence, re.IGNORECASE) and re.search(mandatory, sentence, re.IGNORECASE)
        for sentence in sentences
    )
    has_later = any(
        re.search(aadhaar, sentence, re.IGNORECASE) and re.search(later_submission, sentence, re.IGNORECASE)
        for sentence in sentences
    )
    return has_mandatory and has_later


def build_query_plan(
    message: str,
    *,
    named_schemes: int = 0,
    has_previous_scheme: bool = False,
    intent_override: Intent | None = None,
) -> QueryPlan:
    corrected = correct_common_query_typos(message)
    topics = tuple(topics_of(corrected))
    intent = intent_override or classify(corrected, named_schemes=named_schemes)
    lower = corrected.casefold()
    # Profile-summary intent is deliberately narrower than merely mentioning a profile.
    # "Which schemes suit my profile?" is discovery, not a request to dump profile fields.
    mentions_profile = bool(re.search(
        r"\b(?:what|which)\s+(?:information|details|data)\s+(?:do you|have you)\s+(?:currently\s+)?(?:have\s+)?(?:saved|stored|recorded)\b.{0,30}\babout me\b|"
        r"\btell me what (?:information|details|data) you (?:currently\s+)?(?:have\s+)?(?:saved|stored|recorded) about me\b|"
        r"\bwhat do you know about me\b|\bwhat (?:information|details) do you currently have about me\b|"
        r"\btell me what you have (?:recorded|stored|saved) about my profile\b|"
        r"\bshow|summari[sz]e|list|review\b.{0,45}\bmy (?:saved )?(?:profile|details|circumstances)\b|"
        r"\b(?:based on|from) (?:the )?(?:details|information) i (?:provided|shared)\b.{0,120}\babout me\b|"
        r"\bmy saved profile\b.{0,35}\b(?:what|which|show|summari[sz]e)\b|"
        r"मेरी प्रोफ़ाइल में (?:क्या|कौन सी) जानकारी|मेरे बारे में (?:क्या|कौन सी) जानकारी", lower, re.I
    ))
    requests_discovery = bool(re.search(
        r"\b(?:which|what)\s+(?:government\s+|welfare\s+)?schemes?\b|"
        r"\b(?:find|show|suggest|recommend|discover|identify|list|explore|exploring|browse|help me find)\b.{0,100}\bschemes?\b|"
        r"\bschemes?\b.{0,100}\b(?:relevant|suitable|help|match|support|available|for me|for students|for farmers)\b|"
        r"कौन.*योजना|योजनाएँ.*मेरे लिए", lower, re.I
    ))
    parts = split_subquestions(message)
    follow_up = bool(has_previous_scheme and refers_to_previous(message))
    multi = len(parts) > 1 or len(topics) > 1
    multi_intents: tuple[str, ...] = ()
    if intent is not Intent.REPORT_CHANGE:
        if mentions_profile and requests_discovery:
            planned = [Intent.PROFILE_SUMMARY.value, Intent.ELIGIBILITY_CHECK.value]
            if named_schemes and topics:
                planned.append(Intent.SCHEME_INFO.value)
            multi_intents = tuple(planned)
        elif named_schemes and topics and intent is Intent.ELIGIBILITY_CHECK:
            multi_intents = (Intent.ELIGIBILITY_CHECK.value, Intent.SCHEME_INFO.value)
        elif named_schemes and topics and mentions_profile and intent is Intent.PROFILE_SUMMARY:
            multi_intents = (Intent.PROFILE_SUMMARY.value, Intent.SCHEME_INFO.value)
    return QueryPlan(
        intent=intent,
        topics=topics,
        subquestions=parts,
        is_multi_part=multi,
        is_follow_up=follow_up,
        mentions_profile=mentions_profile,
        requests_discovery=requests_discovery,
        multi_intents=multi_intents,
    )
