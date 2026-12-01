"""Find schemes a citizen names in a message. Matching is lexical against catalogue names / codes (no model involved)."""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.chat.guards import display_name
from app.chat.intents import normalise
from app.core.enums import DataOrigin
from app.core.config import Settings
from app.models import Scheme

_STOP = {"the", "of", "and", "for", "scheme", "yojana", "programme", "program", "mission", "a", "to", "in", "on", "scheme.", "pradhan", "mantri"}
_TOKEN = re.compile(r"[\w₹]+", re.UNICODE)
_DEMONSTRATIVE = re.compile(r"\b(?:this|that|the same|it|its|these|those|those documents|these documents|that benefit|those benefits|the above)\b|इस योजना|उस योजना|यह योजना|इसके|इसमें|इसका|इसकी|इससे|इन दस्तावेज़ों|उन दस्तावेज़ों", re.IGNORECASE)

# Short public abbreviations and common citizen names for the selected 50-scheme
# research cohort. Every alias is tied to a canonical catalogue slug; aliases do not
# create schemes or rules, and a match is accepted only if that exact code exists.
SCHEME_ALIASES: dict[str, tuple[str, ...]] = {
    "nsap-ignoaps": ("NSAP old age pension", "IGNOAPS", "Indira Gandhi old age pension"),
    "ignwps": ("IGNWPS", "Indira Gandhi widow pension"),
    "igndps": ("IGNDPS", "Indira Gandhi disability pension"),
    "pmmvy": ("PMMVY", "Matru Vandana", "Maternity Benefit Programme"),
    "pmuy2": ("PMUY", "Ujjwala", "Ujjwala 2.0", "Pradhan Mantri Ujjwala"),
    "pmay-u": ("PMAY-U", "PMAY Urban", "Awas Yojana Urban"),
    "pmsfss": ("Post Matric SC Scholarship", "SC Post-Matric Scholarship"),
    "postsm": ("Post Matric Minority Scholarship", "Minority Post-Matric Scholarship"),
    "mcm-min": ("Merit Cum Means Scholarship", "MCM Minority Scholarship"),
    "post-dis": ("Post Matric Disability Scholarship", "Scholarship Students With Disabilities"),
    "csss-cus": ("PM-USP", "PM USP", "CSSS", "Central Sector Scholarship for College Students"),
    "pmis": ("PM Internship Scheme", "PMIS"),
    "pmv": ("PM Vishwakarma", "Vishwakarma Scheme"),
    "nps-tsep": ("National Pension Scheme for Traders", "NPS for Traders", "Self Employed Persons Pension"),
    "aaby": ("AABY", "Aam Aadmi Bima"),
    "pmjjby": ("PMJJBY", "Jeevan Jyoti Bima"),
    "pmsby": ("PMSBY", "Suraksha Bima"),
    "apy": ("APY", "Atal Pension"),
    "nssw": ("New Swarnima",),
    "pm-kisan": ("PM Kisan", "PM-KISAN", "Kisan Samman Nidhi"),
    "lbsspy": ("Lakshmi Bai Samajik Suraksha Pension",),
    "mmssy": ("Mukhyamantri Shramshakti",),
    "pmssb": ("Bihar Post-Matric Scholarship", "Post Matric Scholarship Bihar"),
    "mmlby": ("Majhi Ladki Bahin", "Ladki Bahin", "Ladki Bahin Yojana"),
    "lbs-wb": ("Lakshmir Bhandar",),
    "wpwb": ("Widow Pension West Bengal",),
    "oapwb": ("Old Age Pension West Bengal",),
    "hdps": ("Haryana Divyang Pension",),
    "mkyh": ("Mahila Kisan Yojana",),
    "dls": ("Delhi Ladli", "Ladli Scheme Delhi"),
    "klp": ("Kalyana Lakshmi Pathakam", "Kalyana Lakshmi"),
    "ssws": ("Shramashakthi Special Women's Scheme",),
    "airavata": ("Airavata Scheme",),
    "pmstn": ("Tamil Nadu Postmatric Scholarship", "Post Matric Scholarship Tamil Nadu"),
    "fesfpc": ("Free Education Scholarship for Professional Courses", "Engineering Medical Agriculture Law Scholarship"),
    "oapsp": ("Punjab Old Age Pension",),
    "wdwps": ("Punjab Widow Pension", "Punjab Destitute Women Pension"),
    "dcps": ("Punjab Dependent Children Pension",),
    "dpyup": ("Uttar Pradesh Divyang Pension", "UP Divyang Pension"),
    "pmcup": ("UP SC ST Pre Matric Scholarship", "Uttar Pradesh SC ST Scholarship"),
    "mrnmspy": ("Mukhyamantri Rajya Nirashrit Mahila Samman Pension",),
    "jmsy": ("Jharkhand Mukhyamantri Shramik Yojana",),
    "dpmss": ("Devnarayan Post Matric Scholarship",),
    "sdas": ("Scholarship for Differently Abled Students",),
    "as-fadw": ("Abhayakiranam", "Destitute Widows Financial Assistance"),
    "ssspy": ("Samagr Samajik Suraksha Pension", "Samagra Samajik Suraksha Pension"),
    "mbpy": ("Madhu Babu Pension",),
    "mmvenay": ("Mukhyamantri Vidwa Evam Ekal Naari Awas",),
    "assp": ("Asangathita Shramik Sahayika Prakalpa",),
    "issspwd": ("Integrated Social Security Scheme Women in Distress",),
}


def alias_matches(text: str) -> list[str]:
    """Return canonical ``MYS-<slug>`` codes matched by exact alias phrases."""
    norm = normalise(text)
    matches: list[tuple[int, str]] = []
    for slug, aliases in SCHEME_ALIASES.items():
        for alias in aliases:
            phrase = normalise(alias)
            # Accept explicit three-letter uppercase scheme acronyms such as APY,
            # while rejecting ordinary short words that could create false matches.
            if len(phrase) < 4 and not (alias.isupper() and len(phrase) >= 3):
                continue
            if re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", norm):
                matches.append((len(phrase), f"MYS-{slug}"))
                break
    matches.sort(reverse=True)
    return list(dict.fromkeys(code for _length, code in matches))


def _tokens(s: str) -> list[str]:
    return [t for t in _TOKEN.findall(normalise(s)) if t not in _STOP]


def refers_to_previous(text: str) -> bool:
    return bool(_DEMONSTRATIVE.search(normalise(text)))


def resolve_schemes(db: Session, text: str, settings: Settings, limit: int = 3) -> list[tuple[str, str]]:
    """Resolve explicit scheme names/aliases before considering fuzzy token matches.

    Explicit aliases and complete catalogue names take precedence. This prevents a
    query such as "Haryana Divyang Pension Scheme" from also matching another
    scheme merely because its shorter name contains the generic words "Divyang
    Pension". Fuzzy token matching is reserved for queries with no explicit hit.
    """
    norm = normalise(text)
    q = select(Scheme.scheme_code, Scheme.name)
    if not settings.demo_mode:
        q = q.where(Scheme.data_origin != DataOrigin.SYNTHETIC_FIXTURE)
    rows = list(db.execute(q))

    alias_codes = set(alias_matches(text))
    explicit: dict[str, tuple[int, str, str]] = {}
    for code, name in rows:
        canonical = normalise(display_name(name))
        matched_phrases: list[str] = []
        if len(canonical) >= 4 and re.search(rf"(?<!\w){re.escape(canonical)}(?!\w)", norm):
            matched_phrases.append(canonical)
        slug = code.removeprefix("MYS-")
        if code in alias_codes:
            for alias in SCHEME_ALIASES.get(slug, ()):
                phrase = normalise(alias)
                if phrase and re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", norm):
                    matched_phrases.append(phrase)
        if matched_phrases:
            phrase = max(matched_phrases, key=len)
            previous = explicit.get(code)
            candidate = (len(phrase), code, name)
            if previous is None or candidate[0] > previous[0]:
                explicit[code] = candidate

    if explicit:
        # Preserve multiple explicitly named schemes for comparisons, but remove
        # shorter canonical-name matches fully contained in a longer explicit name.
        selected = sorted(explicit.values(), reverse=True)
        kept: list[tuple[int, str, str]] = []
        for item in selected:
            phrase = normalise(display_name(item[2]))
            if any(phrase and phrase in normalise(display_name(other[2]))
                   and phrase != normalise(display_name(other[2])) for other in kept):
                continue
            kept.append(item)
        return [(code, name) for _score, code, name in kept[:limit]]

    # No explicit alias/full-name match: allow distinctive codes and conservative
    # three-token fuzzy matching. Two-token phrases such as "divyang pension" are
    # intentionally ambiguous and must not silently choose a state scheme.
    words = set(_tokens(text))
    fuzzy: list[tuple[int, str, str]] = []
    for code, name in rows:
        code_norm = code.casefold()
        if re.search(r"[-_\d]", code_norm) and re.search(rf"(?<![\w-]){re.escape(code_norm)}(?![\w-])", norm):
            fuzzy.append((len(code_norm) + 100, code, name))
            continue
        tokens = _tokens(display_name(name))
        if len(tokens) >= 3 and all(token in words for token in tokens):
            fuzzy.append((sum(len(token) for token in tokens), code, name))
    fuzzy.sort(reverse=True)
    return [(code, name) for _score, code, name in fuzzy[:limit]]

