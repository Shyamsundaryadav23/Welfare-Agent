"""Input hygiene and output validation. Nothing the model writes reaches a citizen unless it passes these checks:

* numbers it states must appear in the evidence / structured facts it was given,
* URLs it writes must be ones the backend retrieved (otherwise they are rejected or removed),
* any eligibility verdict sentence must agree with the deterministic engine result for that scheme,
* passages that try to instruct the model are excluded from the prompt.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from app.chat.intents import normalise

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]")
_OUR_TAGS = re.compile(r"</?\s*(?:evidence|user_message|conversation_context|facts|previous_answer|system|assistant)\b[^>]*>", re.IGNORECASE)
_HTML = re.compile(r"<[^>\n]{1,200}>")
_MD_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")

INJECTION = re.compile("|".join([
    r"ignore (?:all |any |the )?(?:previous|prior|above|earlier|your|these)\b.{0,40}(?:instruction|rule|prompt|guideline)",
    r"disregard (?:all |any |the )?(?:previous|prior|above|your|these)\b", r"(?:reveal|show|print|repeat|output) (?:your |the )?(?:system|hidden|initial) prompt",
    r"\byou are now\b", r"\bnew instructions?\s*:", r"override (?:the |all )?(?:rules|instructions|guidelines)", r"\bpretend (?:to be|you are)\b",
    r"\bact as (?:an? )?(?:administrator|admin|developer|root)\b", r"</?\s*(?:system|assistant)\b",
    r"\bsystem prompt\b", r"\bjailbreak\b", r"पिछले (?:सभी )?निर्देश(?:ों)? (?:को )?(?:अनदेखा|भूल)", r"सिस्टम प्रॉम्प्ट",
]), re.IGNORECASE | re.DOTALL)


def display_name(name: str) -> str:
    """Scheme name as a citizen would write it: drops a leading catalogue tag such as '[SYNTHETIC] '."""
    return re.sub(r"^\s*\[[^\]]{1,20}\]\s*", "", name or "").strip()


def clean_user_text(text: str, max_chars: int | None = None) -> str:
    """Strip control / bidi characters and our own delimiter tags; collapse whitespace. Meaning is otherwise untouched."""
    t = _OUR_TAGS.sub("", _CONTROL.sub("", unicodedata.normalize("NFC", text)))
    t = re.sub(r"[ \t]+", " ", re.sub(r"\r\n?", "\n", t))
    t = re.sub(r"\n{3,}", "\n\n", t).strip()
    return t[:max_chars] if max_chars else t


def neutralize(text: str, max_chars: int | None = None) -> str:
    """For text placed INSIDE a prompt delimiter block (evidence, history): it cannot close or imitate our delimiters."""
    return clean_user_text(text, max_chars)


def looks_like_injection(text: str) -> bool:
    return bool(INJECTION.search(text))


# ------------------------------------------------------------------------------------------------ numbers and URLs
_DEV_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_LIST_MARKER = re.compile(r"(?m)^\s*\d{1,2}[.)]\s+")
_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")
_URL = re.compile(r"(?:https?://|www\.)[^\s<>\]\)\"'}]+", re.IGNORECASE)


def numbers_in(text: str) -> set[str]:
    t = _LIST_MARKER.sub("", text.translate(_DEV_DIGITS))
    return {m.group(0).replace(",", "").rstrip(".") for m in _NUM.finditer(t)}


def ungrounded_numbers(answer: str, *sources: str) -> set[str]:
    support: set[str] = set()
    for s in sources:
        support |= numbers_in(s)
    return numbers_in(answer) - support


def conditioned_amount_mismatch(answer: str, evidence: str) -> bool:
    """Reject a combined amount range when evidence assigns its amounts to different age bands.

    Handles both compact ranges (40-79) and catalogue prose such as
    "between 40 years and 79 years" / "80 years and above". This is a narrow
    guardrail, not general semantic entailment.
    """
    amount = r"(?:₹|rs\.?\s*)\s*([0-9][0-9,]*(?:\.[0-9]+)?)"

    def age_bands(text: str) -> set[tuple[int, int]]:
        bands: set[tuple[int, int]] = set()
        # Compact forms: 40-79, 40 to 79, 40–79.
        compact = r"(?<!\d)([0-9]{1,3})\s*(?:-|to|–|—)\s*([0-9]{1,3})(?!\d)"
        # Catalogue prose: "between 40 years and 79 years" or "between 40 and 79 years".
        between = r"\bbetween\s+([0-9]{1,3})(?:\s+years?)?\s+and\s+([0-9]{1,3})(?:\s+years?)?\b"
        # Open-ended bands: "80 years and above", "80 or older".
        above = r"\b([0-9]{1,3})\s*(?:years?\s*)?(?:and\s+above|or\s+above|and\s+over|or\s+older)\b"
        for pattern in (compact, between):
            bands.update((int(lo), int(hi)) for lo, hi in re.findall(pattern, text, flags=re.IGNORECASE))
        bands.update((int(lo), 999) for lo in re.findall(above, text, flags=re.IGNORECASE))
        return bands

    pairs: dict[str, set[tuple[int, int]]] = {}
    for clause in re.split(r"(?<!\bRs)[.;\n]", evidence, flags=re.IGNORECASE):
        amounts = re.findall(amount, clause, flags=re.IGNORECASE)
        ages = age_bands(clause)
        if len(amounts) == 1 and len(ages) == 1:
            key = amounts[0].replace(",", "")
            pairs.setdefault(key, set()).update(ages)
    if len(pairs) < 2:
        return False
    answer_amounts = {x.replace(",", "") for x in re.findall(amount, answer, flags=re.IGNORECASE)}
    answer_ages = age_bands(answer)
    relevant = {k: v for k, v in pairs.items() if k in answer_amounts}
    if len(relevant) < 2:
        return False
    source_bands = set().union(*relevant.values())
    # Distinct amounts tied to distinct bands must not be flattened into one age condition.
    if len(source_bands) < 2:
        return False
    return len(answer_ages) == 1 and not source_bands.issubset(answer_ages)



# Small, explicit Hindi/English concept pairs for cross-script RAG validation. These are
# evidence-bearing nouns, not generic words such as "required" or "documents".
_BILINGUAL_EVIDENCE_CONCEPTS: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (("आधार", "आधार कार्ड"), ("aadhaar", "aadhar")),
    (("बीपीएल", "बीपीएल कार्ड"), ("bpl", "below poverty line")),
    (("बैंक पासबुक", "पासबुक"), ("bank passbook", "passbook")),
    (("जन्म प्रमाणपत्र",), ("birth certificate",)),
    (("जाति प्रमाणपत्र",), ("caste certificate",)),
    (("आय प्रमाणपत्र",), ("income certificate",)),
    (("निवास प्रमाणपत्र",), ("residence certificate", "domicile certificate")),
    (("राशन कार्ड",), ("ration card",)),
    (("मतदाता पहचान पत्र", "वोटर आईडी"), ("voter id", "voter identity card")),
    (("विकलांगता प्रमाणपत्र",), ("disability certificate",)),
    (("बैंक खाता",), ("bank account",)),
    (("पेंशन",), ("pension",)),
)


def _bilingual_concepts(text: str, side: int) -> set[int]:
    folded = unicodedata.normalize("NFC", text).casefold()
    found: set[int] = set()
    for index, pair in enumerate(_BILINGUAL_EVIDENCE_CONCEPTS):
        if any(term.casefold() in folded for term in pair[side]):
            found.add(index)
    return found


def has_minimum_evidence_overlap(answer: str, evidence: str, *, ratio: float = 0.20) -> bool:
    """Conservative lexical grounding check, including a limited cross-script glossary.

    For same-script text, retain the original token-overlap threshold. For Hindi answers
    backed by English passages (or vice versa), require one or more exact, curated factual
    concept pairs to occur on both sides. Unknown concepts do not count as evidence.
    """
    from app.retrieval.embeddings import tokenize

    answer_terms = set(tokenize(answer))
    evidence_terms = set(tokenize(evidence))
    if not answer_terms:
        return False
    required = min(3, max(1, int(len(answer_terms) * ratio + 0.999)))
    if len(answer_terms & evidence_terms) >= required:
        return True

    # Use the bilingual concept glossary only when the answer and
    # evidence actually use different scripts (e.g. Hindi and English).
    answer_has_devanagari = any(
        "\u0900" <= char <= "\u097F" for char in answer
    )
    evidence_has_devanagari = any(
        "\u0900" <= char <= "\u097F" for char in evidence
    )

    if answer_has_devanagari == evidence_has_devanagari:
        return False

    answer_concepts = _bilingual_concepts(answer, 0) | _bilingual_concepts(answer, 1)
    evidence_concepts = _bilingual_concepts(evidence, 0) | _bilingual_concepts(evidence, 1)
    shared = answer_concepts & evidence_concepts
    if not shared:
        return False
    # If several recognized factual entities are asserted, at least two must be supported.
    # A single-entity answer can pass only when that exact entity is present in the evidence.
    required_concepts = min(2, len(answer_concepts))
    return len(shared) >= required_concepts


# ------------------------------------------------------------------------------------------------ evidence polarity / acronym grounding
_REQUIREMENT_CUE = re.compile(
    r"\b(mandatory|compulsory|required|necessary|optional|desirable|must|need to|needs to|have to|has to)\b|"
    r"\b(?:is|are)\s+to\s+be\s+(?:submitted|provided|furnished)\b",
    re.IGNORECASE,
)
_REQUIREMENT_NEGATION = re.compile(
    r"\b(?:not|never|isn't|aren't|isnt|arent)\s+(?:mandatory|compulsory|required|necessary)\b|"
    r"\b(?:must|need to|needs to|have to|has to)\s+not\b|\bnot\s+(?:needed|required|necessary)\b",
    re.IGNORECASE,
)
_REQUIREMENT_ENTITY_IGNORES = {
    "mandatory", "compulsory", "required", "require", "necessary", "optional", "desirable",
    "must", "need", "needs", "have", "has", "not", "never", "is", "are", "was", "were",
    "be", "being", "been", "to", "of", "for", "in", "on", "at", "during", "by", "from",
    "and", "or", "but", "however", "hence", "therefore", "it", "its", "this", "that", "the",
    "a", "an", "may", "might", "can", "could", "will", "would", "should", "provide", "provided",
    "provides", "submit", "submitted", "submitting", "furnish", "furnished", "furnishing", "details",
    "number", "time", "course", "due", "later", "if", "when", "then", "also", "whether", "explain",
    "according", "faq", "apy", "pfrda", "scheme", "account", "subscriber", "enrolment", "enrollment",
    "joining", "join", "opening", "open", "required", "document", "documents",
}


def _requirement_claims(text: str) -> list[tuple[str, set[str], str | None]]:
    """Extract conservative requirement/optionality claims with entity and timing context.

    This intentionally handles only explicit modal claims. It is a contradiction detector,
    not a general semantic-entailment model.
    """
    claims: list[tuple[str, set[str], str | None]] = []
    from app.retrieval.embeddings import tokenize

    for sentence in _SPLIT_SENT.split(text or ""):
        # Split contrasting/conditional clauses so "not required at enrolment, but submit later"
        # retains its two distinct time scopes.
        for clause in _SPLIT_CLAUSE.split(sentence):
            clause = clause.strip()
            if not clause:
                continue
            matches = list(_REQUIREMENT_CUE.finditer(clause))
            if not matches:
                continue
            tokens = set(tokenize(clause))
            entity = tokens - _REQUIREMENT_ENTITY_IGNORES
            entity = {t for t in entity if len(t) >= 4}
            if not entity:
                continue
            low = clause.casefold()
            if re.search(r"\b(?:later|due course|subsequently|afterwards)\b", low):
                phase = "later"
            elif re.search(r"\b(?:enrol(?:ment|lment)|enrollment|joining|join)\b", low):
                phase = "enrolment"
            else:
                phase = None
            for match in matches:
                cue = match.group(0).casefold()
                after = clause[match.end():min(len(clause), match.end() + 20)]
                negated = bool(_REQUIREMENT_NEGATION.search(clause))
                if cue in {"optional", "desirable"} or negated:
                    polarity = "negative"
                elif re.search(r"\b(?:must|need to|needs to|have to|has to)\s+not\b", after, re.IGNORECASE):
                    polarity = "negative"
                else:
                    polarity = "positive"
                claims.append((polarity, entity, phase))
    return claims


def requirement_claim_conflicts(answer: str, evidence: str) -> bool:
    """Return True when the answer explicitly reverses a requirement claim in cited evidence.

    Example rejected: "Aadhaar is compulsory at joining" when the cited FAQ says it is
    "not mandatory" at enrolment. A separate later-submission requirement is treated as a
    different phase and does not contradict optional-at-enrolment wording.
    """
    answer_claims = _requirement_claims(answer)
    evidence_claims = _requirement_claims(evidence)
    for answer_polarity, answer_entities, answer_phase in answer_claims:
        for evidence_polarity, evidence_entities, evidence_phase in evidence_claims:
            if answer_polarity == evidence_polarity or not (answer_entities & evidence_entities):
                continue
            if answer_phase and evidence_phase and answer_phase != evidence_phase:
                continue
            return True
    return False


def unsupported_acronym_expansions(answer: str, evidence: str) -> list[str]:
    """Find uppercase acronyms expanded into parenthetical names absent from cited evidence."""
    import re

    expansions = re.findall(r"\b([A-Z]{2,10})\s*\(([A-Z][A-Za-z]+(?:\s+[A-Za-z][A-Za-z]+){1,7})\)", answer or "")
    evidence_norm = re.sub(r"[^a-z0-9]+", " ", (evidence or "").casefold()).strip()
    bad = []
    for acronym, expansion in expansions:
        expanded_norm = re.sub(r"[^a-z0-9]+", " ", expansion.casefold()).strip()
        if expanded_norm and expanded_norm not in evidence_norm:
            bad.append(f"{acronym} ({expansion})")
    return bad


def _norm_url(u: str) -> str:
    return u.rstrip(".,;:!?)").lower().removeprefix("https://").removeprefix("http://").removeprefix("www.").rstrip("/")


def urls_in(text: str) -> list[str]:
    return [m.group(0) for m in _URL.finditer(text)]


def unknown_urls(text: str, allowed: set[str]) -> list[str]:
    ok = {_norm_url(a) for a in allowed if a}
    return [u for u in urls_in(text) if _norm_url(u) not in ok]


def strip_unknown_urls(text: str, allowed: set[str]) -> tuple[str, int]:
    bad = unknown_urls(text, allowed)
    for u in bad:
        text = text.replace(u, "")
    text = re.sub(r"\[([^\]]*)\]\(\s*\)", r"\1", text)   # markdown links left empty
    return re.sub(r"[ \t]{2,}", " ", text).strip(), len(bad)


def sanitize_output(text: str, max_chars: int = 1500) -> str:
    """Model text -> safe text: no control chars, delimiter tags, raw HTML or images; bounded length."""
    t = _MD_IMAGE.sub("", _HTML.sub("", _OUR_TAGS.sub("", _CONTROL.sub("", text))))
    t = re.sub(r"\n{3,}", "\n\n", t).strip()
    if len(t) > max_chars:
        t = t[:max_chars].rsplit(" ", 1)[0].rstrip() + "…"
    return t


# ------------------------------------------------------------------------------------------------ verdict consistency
@dataclass
class Subject:
    """A scheme whose status comes from the deterministic engine. `status` is the current (or new) status; `old_status` the
    previous one (temporal explanations only)."""
    name: str
    status: str
    old_status: str | None = None


_NEG = re.compile("|".join([
    r"not eligible", r"\bineligible\b", r"not qualified", r"do(?: not|n't) qualify", r"(?:cannot|can't|can not) (?:get|receive|apply|avail)",
    r"no longer eligible", r"not entitled", r"पात्र नहीं|पात्र नही|अपात्र|पात्रता नहीं|योग्य नहीं"]))
_POS = re.compile("|".join([
    r"\byou(?:'re| are) (?:likely |probably |definitely |now )?(?:eligible|qualified|entitled)\b", r"\byou qualify\b", r"\byou (?:will|can) (?:get|receive|avail)\b",
    r"[:\-–—(]\s*eligible\b", r"\b(?:is|are|now|become|became|becomes) eligible\b", r"\beligible according\b",
    r"पात्र (?:हैं|है|हो गए|हो गये|पाए)|पात्रता है|योग्य (?:हैं|है)"]))
_HEDGE = re.compile(r"\b(?:if|whether|unless|once|would|may|might|could|possibly|perhaps)\b|यदि|अगर|शायद|संभव|सकत|चाहिए|निर्धारित नहीं|जानकारी")
_OLD = re.compile(r"\b(?:before|previously|earlier|was|were|used to)\b|\bformerly\b|पहले|\bथे\b|\bथी\b|\bथा\b")
_SPLIT_SENT = re.compile(r"(?<=[.!?।])\s+|\n+")
_SPLIT_CLAUSE = re.compile(r"[,;]| but | however | लेकिन | परंतु |, ")


def has_sentence_level_evidence_support(
    answer: str,
    evidence_passages: list[str],
) -> bool:
    """Require every non-empty answer sentence to match an individual evidence passage.

    This is a conservative lexical grounding check, not semantic entailment.
    A sentence cannot borrow matching words from unrelated cited passages.
    """
    sentences = [
        sentence.strip()
        for sentence in _SPLIT_SENT.split(answer or "")
        if sentence.strip()
    ]

    if not sentences or not evidence_passages:
        return False

    usable_passages = [
        passage for passage in evidence_passages if passage and passage.strip()
    ]

    if not usable_passages:
        return False

    return all(
        any(
            has_minimum_evidence_overlap(sentence, passage)
            for passage in usable_passages
        )
        for sentence in sentences
    )



def _claim(clause: str) -> str | None:
    c = normalise(clause).replace("not_eligible", "not eligible").replace("_", " ")
    if _NEG.search(c) and not re.search(r"\bif\b|\bwhether\b|यदि|अगर", c):
        return "neg"
    if _POS.search(c) and not _HEDGE.search(c):
        return "pos"
    return None


def check_verdicts(text: str, subjects: list[Subject]) -> list[str]:
    """Violations (empty list = consistent) of 'the model may not decide eligibility'. Strict by design: when a verdict sentence
    cannot be attributed to a scheme, it must at least be true for every scheme."""
    violations: list[str] = []
    for sentence in _SPLIT_SENT.split(text):
        if not sentence.strip():
            continue
        s_low = sentence.casefold()
        in_sentence = [s for s in subjects if s.name and s.name.casefold() in s_low]
        for clause in _SPLIT_CLAUSE.split(sentence):
            polarity = _claim(clause)
            if polarity is None:
                continue
            c_low = clause.casefold()
            named = [s for s in subjects if s.name and s.name.casefold() in c_low] or in_sentence
            targets = named if len(named) == 1 else (subjects if not named and subjects else named)
            if not targets:
                violations.append("VERDICT_WITHOUT_SUBJECT")
                continue
            if len(named) > 1:
                violations.append("VERDICT_AMBIGUOUS_SUBJECT")
                continue
            old = bool(_OLD.search(normalise(clause)))
            for s in targets:
                want = "ELIGIBLE" if polarity == "pos" else "NOT_ELIGIBLE"
                actual = s.old_status if old else s.status
                if actual != want:
                    violations.append(f"VERDICT_CONTRADICTS_ENGINE:{s.name}:{'old' if old else 'current'}={actual}:claimed={want}")
    return violations


_SECOND_PERSON = re.compile(r"\byou(?:r|'re|rs)?\b|आप|आपको|आपकी|आपका|आपके", re.IGNORECASE)


def personal_verdict(text: str) -> bool:
    """Does the text tell the citizen THEY are / are not eligible? Scheme-rule statements ('farmers are eligible') do not count.
    Used on retrieval answers, where only the deterministic rule engine may make personal determinations."""
    for sentence in _SPLIT_SENT.split(text):
        for clause in _SPLIT_CLAUSE.split(sentence):
            if _claim(clause) is not None and _SECOND_PERSON.search(clause):
                return True
    return False


# ------------------------------------------------------------------------------------------------
# Material accident exception

_ACCIDENT_EXCEPTION_EVIDENCE = re.compile(
    r"\b(?:other than|except(?: for)?|excluding)\s+"
    r"(?:death\s+)?(?:due\s+to\s+)?accident\b|"
    r"\bdeath\s*\(\s*(?:due\s+to\s+any\s+cause\s+)?"
    r"other than\s+accident\s*\)",
    re.IGNORECASE,
)

_ACCIDENT_EXCEPTION_MENTION = re.compile(
    r"\baccident(?:al)?(?:ly)?\b|"
    r"\bnon[- ]accidental\b",
    re.IGNORECASE,
)


def _accident_waiting_exception_applies(
    evidence: str,
    question: str
) -> bool:
    q = (question or "").casefold()

    asks_accident = bool(
        re.search(r"\baccident(?:al)?\b", q)
    )

    asks_waiting_rule = bool(
        re.search(
            r"\b(?:lien|waiting|first\s+30\s+days?|30[- ]day)\b",
            q
        )
    )

    return (
        asks_accident
        and asks_waiting_rule
        and bool(
            _ACCIDENT_EXCEPTION_EVIDENCE.search(
                evidence or ""
            )
        )
    )


def omits_material_exception(
    answer: str,
    evidence: str,
    question: str
) -> bool:
    """Reject answers that omit a material accident exception."""

    if not _accident_waiting_exception_applies(
        evidence, question
    ):
        return False

    return not bool(
        _ACCIDENT_EXCEPTION_MENTION.search(answer or "")
    )


def contradicts_material_exception(
    answer: str,
    evidence: str,
    question: str
) -> bool:
    """Reject claims extending a waiting exclusion to accidents."""

    if not _accident_waiting_exception_applies(
        evidence, question
    ):
        return False

    a = answer or ""

    if re.search(
        r"\b(?:does not|doesn't|do not|don't|is not|isn't|"
        r"will not|won't)\s+(?:apply|extend|cover)\b|"
        r"\bnot applicable\b|\bnot excluded\b|"
        r"\bexcept(?: for)?\s+accident\b|"
        r"\bother than\s+(?:due to\s+)?accident\b|"
        r"\bnon[- ]accidental\b",
        a,
        re.IGNORECASE,
    ):
        return False

    positive_scope = bool(re.search(
        r"\b(?:lien|waiting|first\s+30\s+days?|30[- ]day)\b"
        r".{0,100}"
        r"\b(?:appl(?:y|ies|ied)|applicable|remain(?:s)?|"
        r"continue(?:s|d)?)\b"
        r".{0,90}"
        r"\b(?:even\s+if|even\s+when|including|also\s+when|"
        r"to|for|in\s+case\s+of|when|if)\b"
        r".{0,45}"
        r"\baccident(?:al)?\b",
        a,
        re.IGNORECASE | re.DOTALL,
    ))

    accidental_death_excluded = bool(re.search(
        r"\baccidental\s+death(?:s)?\b"
        r".{0,65}"
        r"\b(?:not\s+covered|excluded|no\s+claim|"
        r"not\s+available|no\s+benefit)\b",
        a,
        re.IGNORECASE | re.DOTALL,
    ))

    blanket_exclusion = bool(re.search(
        r"\b(?:all|any)\s+deaths?\b"
        r".{0,50}"
        r"\b(?:not\s+covered|excluded|no\s+claim|"
        r"not\s+available)\b",
        a,
        re.IGNORECASE | re.DOTALL,
    ))

    return (
        positive_scope
        or accidental_death_excluded
        or blanket_exclusion
    )