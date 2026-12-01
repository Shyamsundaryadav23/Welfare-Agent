"""Deterministic intent routing for obvious English / Hindi messages. Returns None for anything ambiguous, which the service
then sends to the LLM classifier (an ENUMERATED choice only - the model never selects or parameterises backend tools itself)."""
from __future__ import annotations

import re
import unicodedata
from enum import Enum


class Intent(str, Enum):
    ELIGIBILITY_CHECK = "eligibility_check"   # personal eligibility -> deterministic rule engine
    SCHEME_INFO = "scheme_info"               # benefits / documents / conditions / how to apply -> retrieval + grounded answer
    COMPARE_SCHEMES = "compare_schemes"
    REPORT_CHANGE = "report_change"           # circumstance change -> temporal workflow (proposal, then explicit confirmation)
    EXPLAIN_PREVIOUS = "explain_previous"     # rephrase / simplify / translate the previous assistant answer
    HISTORY = "history"                       # previous assessments / state transitions
    MISSING_INFO = "missing_info"
    PROFILE_SUMMARY = "profile_summary"  # show only details stored in the authenticated citizen profile
    RULE_COVERAGE = "rule_coverage"     # report which real schemes have fully authoritative executable rules
    SMALLTALK = "smalltalk"
    UNKNOWN = "unknown"


# What the LLM classifier may return (SMALLTALK / UNKNOWN are not offered: unknown means "ask the citizen to clarify").
LLM_INTENTS = [i.value for i in Intent if i not in (Intent.SMALLTALK, Intent.UNKNOWN)] + ["unknown"]


def normalise(text: str) -> str:
    """Lower-case, collapse whitespace and drop the Devanagari nukta so spelling variants (ज़/ज, फ़/फ) match one pattern."""
    t = unicodedata.normalize("NFD", text).replace("\u093c", "")
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", t).casefold()).strip()


_QUERY_TYPO_FIXES = {
    # Frequently mistyped welfare / insurance vocabulary. Deliberately finite: this is
    # query-only normalization, not spell correction of profile data or source evidence.
    "insurence": "insurance", "insurace": "insurance", "insuarance": "insurance",
    "benifit": "benefit", "benifits": "benefits", "benfits": "benefits",
    "deat": "death", "deth": "death", "deah": "death",
    "accidant": "accident", "accidantal": "accidental", "accidantaly": "accidentally",
    "eligble": "eligible", "eligiblity": "eligibility", "enrolement": "enrolment", "enrolmant": "enrolment",
    "documnts": "documents", "doucments": "documents", "documetns": "documents",
    "wating": "waiting", "premum": "premium", "aplication": "application", "aply": "apply",
    "coverd": "covered", "recieve": "receive", "recieved": "received", "pasess": "passes",
    "aadhar": "aadhaar", "adhar": "aadhaar", "mandetory": "mandatory", "mandtory": "mandatory",
    "penson": "pension", "penshion": "pension", "yojna": "yojana", "yojona": "yojana",
    "goverment": "government", "govtment": "government", "shceme": "scheme", "scheems": "schemes",
    "farner": "farmer", "farmar": "farmer", "studant": "student", "scholership": "scholarship",
}


def correct_common_query_typos(text: str) -> str:
    """Correct a small, explicit set of common welfare-domain misspellings for routing/search.

    The original citizen wording is still retained for the answer prompt and conversation history.
    This is not general spell-checking and never rewrites profile facts.
    """
    return re.sub(r"\b[\w]+\b", lambda m: _QUERY_TYPO_FIXES.get(m.group(0).casefold(), m.group(0)), text, flags=re.IGNORECASE)


def _rx(*parts: str) -> re.Pattern[str]:
    return re.compile("|".join(parts), re.IGNORECASE)


_GREETING = re.compile(r"^(?:hi|hello|hey|namaste|namaskar|good (?:morning|afternoon|evening)|नमस्ते|नमस्कार|हेलो|हैलो)[\s!.,]*$")
_THANKS = re.compile(r"^(?:ok(?:ay)? )?(?:thanks|thank you|thankyou|thx|धन्यवाद|शुक्रिया|थैंक यू)[\s!.,]*$")

_EXPLAIN = _rx(
    r"\b(?:explain|simplify|rephrase|reword|translate|repeat)\s+(?:that|this|it|the (?:above|previous|last) (?:answer|reply|message))\b(?!\s+(?:scheme|yojana|program))",
    r"\b(?:say|tell me|explain) (?:that|it) again\b", r"\bi (?:don't|do not|didn't) understand\b", r"\bwhat do you mean\b",
    r"(?:इसे|इसको|इसका|उसे).{0,30}(?:समझाइए|समझाओ|समझाएं|समझा दीजिए|आसान|सरल|दोहराइए|फिर से)",
    r"समझ नहीं आया", r"फिर से (?:बताइए|समझाइए)")
_EXPLAIN_BY_LANGUAGE = _rx(r"\b(?:simpler|simple|easier|plain) (?:english|hindi|words|terms|language)\b", r"(?:आसान|सरल) ?(?:हिंदी|अंग्रेजी|इंग्लिश|भाषा|शब्दों)")

_CHANGE = _rx(
    r"\b(?:lost|quit|left|got|found|started|joined|changed|switched) (?:my |a |the |an |new )*(?:job|work|employment|business|college|school|course)\b",
    r"\b(?:i|we) (?:have |had )?(?:moved|relocated|shifted|migrated)\b", r"\bmoved to\b",
    r"\bmy (?:annual |monthly |family |household )*(?:income|salary|earnings?)\b.{0,40}\b(?:decreas|increas|drop|fell|fall|reduc|rose|rise|went (?:up|down)|changed|is now|has become|became|are now)",
    r"\b(?:income|salary)\b.{0,30}\b(?:decreased|increased|dropped|reduced|changed)\b",
    r"\bi (?:got|am|was|have) (?:newly )?(?:married|divorced|widowed|separated|retired|laid off|unemployed|promoted)\b",
    r"\b(?:got|became|become) (?:married|divorced|widowed|a student|unemployed|retired)\b", r"\bi (?:have )?(?:graduated|enrolled|dropped out|retired)\b",
    r"\breport (?:a |my )?change\b", r"\bupdate my (?:profile|income|details|information)\b", r"\bchange in my (?:profile|income|circumstances)\b",
    r"(?:आय|आमदनी|कमाई|वेतन|तनख्वाह).{0,25}(?:कम|ज्यादा|बढ|घट|बदल|हो गई|हो गयी|हुई)", r"नौकरी.{0,15}(?:चली गई|छूट|खो|मिल गई|लग गई)",
    r"(?:शादी|विवाह).{0,10}(?:हो गई|हो गया|हुई)", r"तलाक", r"विधवा|विधुर", r"बेरोजगार हो", r"रहने लग[ाी]|शिफ्ट|स्थानांतरित|चला गया|चली गई",
    r"पढाई (?:छोड|शुरू)", r"सेवानिवृत्त", r"बदलाव (?:बताना|दर्ज|करना)", r"प्रोफाइल.{0,10}(?:बदल|अपडेट)")

_PERSONAL_STRONG = _rx(
    r"\bam i (?:still )?(?:eligible|qualified|entitled)\b", r"\bdo i (?:still )?(?:qualify|meet|satisfy)\b", r"\bmy eligibility\b",
    r"\bwill i (?:be eligible|qualify)\b", r"\bcan i (?:join|enrol|enroll|apply for|get)\b", r"\bdo i qualify for\b",
    r"\b(?:check|show|tell me)\b.{0,15}\bmy (?:eligibility|status)\b",
    r"क्या मैं.{0,30}(?:पात्र|जुड़|आवेदन कर)", r"मेरी पात्रता", r"मैं.{0,20}पात्र (?:हूं|हूँ|हो)")

_COMPARE = _rx(r"\b(?:compare|comparison|difference between|differences between|versus|vs\.?|which is better|better than)\b", r"तुलना|अंतर|बेहतर|में फर्क|में क्या फर्क")
_HISTORY = _rx(
    r"\b(?:my history|history of|previous (?:assessment|result|check|eligibility)|earlier (?:assessment|result)|why did (?:my|the)|what changed|before and after|past (?:assessments|changes)|status change|changes? (?:to|in) my eligibility)\b",
    r"इतिहास|पिछला (?:आकलन|परिणाम)|पहले का (?:आकलन|परिणाम)|क्यों बदल|क्या बदला|बदलाव का कारण")
_RULE_COVERAGE = _rx(
    r"\b(?:reviewed|approved|verified|authoritative|executable|structured)\b.{0,60}\b(?:eligibility )?rules?\b",
    r"\b(?:rules?|eligibility rules)\b.{0,60}\b(?:reviewed|approved|verified|authoritative)\b",
    r"\b(?:calculate|assess|check)\b.{0,70}\beligibility\b.{0,60}\b(?:using|with)\b.{0,35}\b(?:reviewed|approved|verified) rules?\b",
    r"\bwhich schemes?\b.{0,100}\b(?:can|do)\b.{0,30}\bactually\s+(?:calculate|assess|check)\b",
)
_MISSING = _rx(
    r"\b(?:what|which) (?:information|details|data|info) (?:do you|are you|is) (?:need|missing|required|still need)", r"\bwhat(?:'s| is) missing\b",
    r"\bmissing (?:information|details|info)\b", r"\bwhat else do you need\b",
    r"कौन सी जानकारी (?:चाहिए|कम)|और क्या जानकारी|जानकारी (?:कम|अधूरी)|क्या जानकारी चाहिए")
_PROFILE_SUMMARY = _rx(
    r"\btell me what you have (?:recorded|stored|saved) about my profile\b|\bwhat information do you have recorded about me\b",
    r"\bwhat (?:information|details|facts) (?:do you currently have|do you have|do you currently have saved|do you have saved|do you have stored|have you saved|are saved|have you stored) about me\b",
    r"\bwhat (?:information|details) do you currently have about me\b|\bwhat information do you have about me\b",
    r"\bwhat have you (?:recorded|stored) about my profile\b|\bwhat details are recorded about me\b",
    r"\bwhat do you know about (?:me|my (?:saved )?profile)\b|\bwhat have you saved about me\b",
    r"\btell me what (?:information|details) you (?:have|currently have|have saved|have stored) about me\b",
    r"\bwhat (?:details|information) did i (?:provide|enter|share)\b.{0,90}\bprofile\b",
    r"\b(?:show|summari[sz]e|list|tell me) (?:my )?(?:saved )?(?:profile|profile details|personal details|details about me)\b",
    r"\bwhat (?:is|are) (?:in|on) my (?:saved )?profile\b|\bwhat is stored in my account\b",
    r"मेरी प्रोफ़ाइल (?:में|की).{0,45}(?:कौन सी|क्या|कितनी) जानकारी",
    r"आपको मेरे बारे में क्या पता|मेरी सहेजी हुई जानकारी बताइए|मेरी प्रोफ़ाइल दिखाइए")
_SCHEME_DISCOVERY = _rx(
    # Discovery is plural/broad: a named scheme's "available eligibility information"
    # is a scheme-information request, not a personal eligibility assessment.
    r"\b(?:find|show|suggest|recommend|discover|identify|list|explore|exploring|browse|help me find)\b.{0,85}\b(?:government\s+|welfare\s+)?schemes\b",
    r"\b(?:which|what)\s+(?:government\s+|welfare\s+)?schemes\b",
    r"\bschemes\b.{0,85}\b(?:relevant|suitable|circumstances|situation|profile|help|match|support|for me|for students|for farmers)\b",
    r"\b(?:find|suggest|recommend|discover|identify)\b.{0,45}\b(?:a|some|any)\s+(?:government\s+|welfare\s+)?scheme\b.{0,60}\b(?:for me|my profile|my situation|my circumstances)\b",
    r"\bbased on (?:my )?(?:saved )?(?:profile|circumstances|details).{0,80}\bschemes\b",
    r"मेरे (?:लिए|परिस्थितियों|प्रोफ़ाइल).{0,50}योजनाएँ|योजनाएँ.{0,50}मेरे लिए (?:उपयुक्त|प्रासंगिक|मददगार)|कौन सी सरकारी योजनाएँ")
_SCHEME_INFO = _rx(
    r"\b(?:documents?|papers|proof|mandatory|compulsory|required|aadhaar|aadhar|kyc|submit|submitted|later|benefits?|benefit amount|amount|how much|how to apply|apply|application|deadline|last date|due date|criteria|requirements?|coverage|cover|covered|insurance|death|died|dies|deceased|pass(?:es|ed)? away|passed away|accident(?:al)?|claim|payout|premium|sum assured|waiting period|lien period|age limit|entry age|minimum age|maximum age|life cover|life insurance|joining|enrolment)\b",
    r"\b(?:who|what age|which age|at what age) (?:is|are|can|may|does) (?:a person |someone |people )?(?:eligible|apply|get|join|enrol|enroll|enter)\b",
    r"\bwho can (?:join|enrol|enroll)\b", r"\b(?:age|eligibility) (?:to join|for joining|to enrol|to enroll)\b",
    r"\beligibility (?:criteria|conditions?|requirements?)\b", r"\bwho (?:is|are|can) (?:eligible|apply|get)\b", r"\babout (?:the |this |that )?scheme\b",
    r"\b(?:kitna|kitni|kitne|labh|faayda|fayda|rashi|mrityu|maut|guzar|durghatna|bima|umar|dastavez|kagaz|aavedan|kaise|paisa|milta|milenge)\b",
    r"दस्तावेज|कागज|प्रमाण पत्र|लाभ|फायदा|राशि|कितना|आवेदन|अप्लाई|अंतिम (?:तिथि|तारीख)|समय सीमा|बीमा|मृत्यु|मौत|गुजर|दुर्घटना|उम्र|आयु|कौन जुड़|कौन शामिल|पैसा|मिलता|मिलेंगे",
    r"कौन(?:-कौन)?(?: सब| सा| से)? पात्र", r"पात्रता (?:मानदंड|शर्त|के नियम)|योग्यता|पात्र कौन|किसे मिल|कौन ले सकत|योजना के बारे में|इस योजना")
_PERSONAL_WEAK = _rx(
    r"\b(?:which|what) schemes?\b", r"\bschemes? (?:for|that (?:can|could) help) me\b", r"\b(?:can|could) i get\b", r"\bhelp me\b",
    r"\b(?:financial|monetary|money|cash) (?:help|assistance|aid|support)\b", r"\bschemes? (?:am i|i am|i can|i may|i might)\b",
    r"(?:कौन|कौन-कौन) ?(?:सी|से)? ?योजना(?:एँ|एं)?.{0,25}(?:मिल|मेरे|मुझे|मदद|लाभ)", r"सरकारी (?:आर्थिक )?(?:मदद|सहायता)", r"आर्थिक (?:मदद|सहायता)",
    r"मेरे लिए.{0,15}योजना", r"मुझे (?:कौन|कोई).{0,15}योजना")


def is_thanks(text: str) -> bool:
    return bool(_THANKS.match(normalise(text)))


def classify(text: str, *, named_schemes: int = 0) -> Intent | None:
    """Intent for clear-cut messages, else None (ambiguous -> LLM classifier or a clarification question)."""
    t = normalise(text)
    if _GREETING.match(t) or _THANKS.match(t):
        return Intent.SMALLTALK
    info = bool(_SCHEME_INFO.search(t))
    if _EXPLAIN.search(t) or (_EXPLAIN_BY_LANGUAGE.search(t) and not info and named_schemes == 0):
        return Intent.EXPLAIN_PREVIOUS
    if _CHANGE.search(t):
        return Intent.REPORT_CHANGE
    if _HISTORY.search(t):                       # specific intents before the broad "my eligibility" pattern
        return Intent.HISTORY
    if _PROFILE_SUMMARY.search(t):
        return Intent.PROFILE_SUMMARY
    if _MISSING.search(t):
        return Intent.MISSING_INFO
    if _RULE_COVERAGE.search(t):
        return Intent.RULE_COVERAGE
    # Broad, unstructured "find schemes for my circumstances" requests must use
    # the saved-profile deterministic rule engine, never document RAG or LLM routing.
    if _SCHEME_DISCOVERY.search(t):
        return Intent.ELIGIBILITY_CHECK
    if _PERSONAL_STRONG.search(t):
        return Intent.ELIGIBILITY_CHECK
    if _COMPARE.search(t):
        return Intent.COMPARE_SCHEMES
    if info or named_schemes > 0:
        return Intent.SCHEME_INFO
    if _PERSONAL_WEAK.search(t):
        return Intent.ELIGIBILITY_CHECK
    return None


_TOPICS = {
    "documents": _rx(r"\bdocuments?\b|\bpapers\b|\bproof\b|\bcertificate\b|\baadhaar\b|\baadhar\b|\buidai\b|\bkyc\b|\bmandatory\b|\bcompulsory\b|\brequired\b|\bsubmit(?:ted|ting)?\b|\blater\b", r"दस्तावेज|कागज|प्रमाण पत्र|dastavez|kagaz"),
    "benefits": _rx(
        r"\bbenefits?\b|\bamount\b|\bhow much\b|\bcover(?:age|ed)?\b|\binsurance\b|\bdeath\b|\bdied\b|\bdies\b|\bdeceased\b|\bpass(?:es|ed)? away\b|\baccident(?:al)?\b|\bclaim\b|\bpayout\b|\bpremium\b|\bsum assured\b|\bwaiting period\b|\blien period\b|\blife cover\b",
        r"लाभ|फायदा|राशि|कितना|मृत्यु|मौत|गुजर|दुर्घटना|पैसा|मिलता|labh|faayda|fayda|rashi|kitna|maut|mrityu|durghatna",
    ),    
    "eligibility": _rx(
        r"\beligib|\bcriteria\b|\brequirements?\b|\bwho (?:can|is|are)\b|"
        r"\bage limit\b|\bminimum age\b|\bmaximum age\b|\bwhat age\b|"
        r"\bat what age\b|\bwhich age\b|"
        r"\b(?:who can|can i|how to) join\b|"
        r"\benrol(?:ment|l)?\b|\benroll(?:ment)?\b|\bqualify\b",
        r"पात्र|योग्यता|उम्र|आयु|कौन जुड़|कौन शामिल|umar|patra",
    ),    
    "application": _rx(
        r"\bapplication\b|"
        r"\bhow\s+to\s+apply\b|"
        r"\bhow\s+(?:do|can|should)\s+i\s+apply\b|"
        r"\bwhere\s+(?:can|do)\s+i\s+apply\b|"
        r"\bapply\s+online\b|"
        r"\bapplication\s+process\b|"
        r"\bdeadline\b|\blast date\b",
        r"आवेदन.{0,20}(?:कैसे|प्रक्रिया|कहाँ|करें|करना)|"
        r"(?:कैसे|कहाँ).{0,20}आवेदन|"
        r"अंतिम (?:तिथि|तारीख)|aavedan.{0,20}(?:kaise|prakriya)",
    ),}
# Field relevance and short lexical expansions for the current offline hashing retriever.
# Multiple short queries are safer than one long query with an impossible overlap threshold.
TOPIC_FIELDS = {"documents": ("documents_text",), "benefits": ("benefits", "details"), "eligibility": ("eligibility_text",),
                "application": ("application_process",)}
TOPIC_QUERY = {"documents": "required documents identity proof", "benefits": "life insurance cover death benefit", "eligibility": "minimum age maximum age enrolment", "application": "application process enrolment"}
TOPIC_QUERY_VARIANTS = {
    "documents": ("documents identity proof bank account", "required certificate documents", "proof needed for enrolment"),
    "benefits": (
        "life cover death benefit insurance", "death due to any reason insurance cover",
        "death during first 30 days lien period", "accidental death non accidental death claim",
        "premium sum assured payout", "benefit amount coverage claim",
    ),
    "eligibility": ("minimum maximum age to join", "who can enrol age limit", "eligibility conditions subscriber"),
    "application": ("how to apply enrolment process", "application form participating bank", "joining procedure"),
}


def topics_of(text: str) -> list[str]:
    """Return every information facet requested, in a stable retrieval-priority order."""
    t = normalise(correct_common_query_typos(text))
    priority = ("eligibility", "benefits", "documents", "application")
    return [name for name in priority if _TOPICS[name].search(t)]


def topic_of(text: str) -> str | None:
    """Backward-compatible primary topic; use topics_of() for multi-facet retrieval."""
    topics = topics_of(text)
    return topics[0] if topics else None
