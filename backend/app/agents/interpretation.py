"""Natural-language event interpretation.

The model proposes {attribute, old, new, evidence quote}. Deterministic code then ACCEPTS a change only if
  * the attribute exists in the schema,
  * the value has the right type/range/enum,
  * the evidence is a verbatim quotation from the user's message,
  * every numeric value appears in the user's own text (lakh/crore expanded).
Anything else is rejected and surfaces as a clarification question. Raw model output is never stored.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.agents.llm import LLMClient, LLMInvalidOutput
from app.agents.nlp_utils import number_is_grounded, quote_in_text
from app.core.attributes import ATTRIBUTES
from app.engine.state_schema import validate_value

PROMPT_VERSION = "extract-v1"
MAX_ATTEMPTS = 2


class ExtractedChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    attribute: str = Field(max_length=100)
    old_value: Any = None
    new_value: Any = None
    evidence: str = Field(min_length=1, max_length=300)


class LLMExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    changes: list[ExtractedChange] = Field(default_factory=list, max_length=10)
    ambiguities: list[str] = Field(default_factory=list, max_length=5)


_VALUE = {"anyOf": [{"type": "number"}, {"type": "string"}, {"type": "boolean"},
                    {"type": "array", "items": {"type": "string"}}, {"type": "null"}]}
EXTRACTION_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["changes", "ambiguities"],
    "properties": {
        "changes": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["attribute", "old_value", "new_value", "evidence"],
            "properties": {"attribute": {"type": "string"}, "old_value": _VALUE, "new_value": _VALUE, "evidence": {"type": "string"}}}},
        "ambiguities": {"type": "array", "items": {"type": "string"}}}}


def _attribute_guide() -> str:
    lines = []
    for name, spec in ATTRIBUTES.items():
        bits = [spec["type"]] + ([f"unit {spec['unit']}"] if spec.get("unit") else []) + \
               ([f"one of {spec['enum']}"] if spec.get("enum") else [])
        lines.append(f"- {name} ({', '.join(bits)}): {spec['description']}")
    return "\n".join(lines)


SYSTEM_PROMPT = f"""You extract changes in a person's circumstances from their message into JSON.
Allowed attributes (use these exact names, nothing else):
{_attribute_guide()}

Rules:
1. Report only changes the user actually states. Map plain statements to the schema (e.g. "I lost my job" -> employment_status = "unemployed").
2. old_value: ONLY if the user states the previous value; otherwise null. Never guess previous values.
3. Money: convert to plain rupees as a number (3.5 lakh = 350000, 2 crore = 20000000).
4. evidence: copy the exact words from the user's message that support the change (verbatim).
5. Do not output dates; they are handled separately.
6. If something is unclear or conflicting, add a short note to `ambiguities` instead of guessing.
7. If the message describes no change to the listed attributes, return an empty `changes` list.
8. `receiving_schemes` may be changed ONLY when the citizen explicitly states which scheme(s) they currently receive, or explicitly says they currently receive none. A question/request such as "which schemes might be affected?" or "which schemes am I receiving?" is NOT a profile change and must never be mapped to `receiving_schemes`.
9. A request to identify affected schemes is a request for the system to calculate dependencies after the stated change; do not ask the citizen to name the affected schemes.
Respond with JSON only."""


class InterpretationFailed(Exception):
    """The model repeatedly produced output that is not valid against the schema."""


@dataclass
class DraftChange:
    attribute: str
    new: Any
    old_stated: Any = None
    evidence: str = ""

    def to_dict(self) -> dict:
        return {"attribute": self.attribute, "new": self.new, "old_stated": self.old_stated, "evidence": self.evidence}


@dataclass
class Interpretation:
    changes: list[DraftChange] = field(default_factory=list)
    unsupported: list[str] = field(default_factory=list)       # attributes the model mentioned that the schema lacks
    rejected: list[dict] = field(default_factory=list)         # {attribute, code} for changes that failed grounding/validation
    ambiguities: list[str] = field(default_factory=list)
    attempts: int = 0
    model: str | None = None
    prompt_version: str = PROMPT_VERSION

    def to_dict(self) -> dict:
        return {"changes": [c.to_dict() for c in self.changes], "unsupported": self.unsupported, "rejected": self.rejected,
                "ambiguities": self.ambiguities, "attempts": self.attempts, "model": self.model,
                "prompt_version": self.prompt_version}


def _normalise_value(attr: str, v: Any) -> Any:
    spec = ATTRIBUTES[attr]
    if isinstance(v, str) and spec.get("enum"):
        return v.strip().casefold()
    if isinstance(v, float) and spec.get("integer") and v == int(v):
        return int(v)
    return v


def _clean_note(s: str) -> str:
    return " ".join(str(s).split())[:200]


_IMPACT_REQUEST = re.compile(
    r"\b(?:which|what)\s+(?:scheme|schemes|scheme assessments?)\b.{0,120}\b(?:affected|impact|change|re-evaluate|depend)\b",
    re.IGNORECASE,
)
_SYSTEM_IMPACT_AMBIGUITY = re.compile(
    r"\b(?:which|what)\s+schemes?\b|\bwhich scheme assessments?\b|\bbeing referred to\b|\bcurrently receiving\b",
    re.IGNORECASE,
)


_RECEIVING_QUERY = re.compile(
    r"\b(?:which|what)\s+(?:government\s+|welfare\s+)?schemes?\b.{0,50}\b(?:am i|do i|are we|do we)\b.{0,35}\b(?:receive|receiving|get|getting)\b",
    re.IGNORECASE,
)
_EXPLICIT_RECEIVING_STATEMENT = re.compile(
    r"\b(?:i|we|my household|my family)\b.{0,60}\b(?:currently\s+)?(?:receive|receives|receiving|get|getting|am enrolled in|are enrolled in)\b.{0,80}",
    re.IGNORECASE,
)
_EXPLICIT_RECEIVE_NONE = re.compile(
    r"\b(?:i|we|my household|my family)\b.{0,50}\b(?:do not|don't|am not|are not|never)\b.{0,35}\b(?:currently\s+)?(?:receive|receiving|get|gettting|enrolled in)\b.{0,80}\b(?:any|a|one|government|welfare)\b.{0,40}\b(?:scheme|yojana|benefit|pension|subsidy)\b",
    re.IGNORECASE,
)


def _explicit_receiving_scheme_statement(text: str) -> bool:
    """Do not infer a profile receipt list from a question about affected schemes."""
    if _RECEIVING_QUERY.search(text or ""):
        return False
    return bool(_EXPLICIT_RECEIVING_STATEMENT.search(text or "") or _EXPLICIT_RECEIVE_NONE.search(text or ""))


def ground_and_validate(extraction: LLMExtraction, text: str) -> Interpretation:
    out = Interpretation()
    seen: dict[str, Any] = {}
    out.ambiguities = [_clean_note(a) for a in extraction.ambiguities if str(a).strip()]
    if _IMPACT_REQUEST.search(text or ""):
        # Which schemes are affected is computed from approved dependency records after
        # the attribute change is parsed; the citizen need not name those schemes.
        out.ambiguities = [note for note in out.ambiguities if not _SYSTEM_IMPACT_AMBIGUITY.search(note)]
    for ch in extraction.changes:
        attr = ch.attribute.strip()
        if attr not in ATTRIBUTES:
            out.unsupported.append(attr[:100])
            continue
        if attr == "receiving_schemes" and not _explicit_receiving_scheme_statement(text):
            out.rejected.append({"attribute": attr, "code": "NO_EXPLICIT_RECEIVING_SCHEME_STATEMENT"})
            continue
        if not quote_in_text(ch.evidence, text):
            out.rejected.append({"attribute": attr, "code": "EVIDENCE_NOT_IN_MESSAGE"})
            continue
        new, old = _normalise_value(attr, ch.new_value), _normalise_value(attr, ch.old_value)
        if new is None or validate_value(attr, new):
            out.rejected.append({"attribute": attr, "code": "INVALID_VALUE"})
            continue
        if old is not None and validate_value(attr, old):
            out.rejected.append({"attribute": attr, "code": "INVALID_OLD_VALUE"})
            continue
        if ATTRIBUTES[attr]["type"] == "number":
            if not number_is_grounded(new, text) or (old is not None and not number_is_grounded(old, text)):
                out.rejected.append({"attribute": attr, "code": "VALUE_NOT_IN_MESSAGE"})
                continue
        if old is not None and old == new:
            out.rejected.append({"attribute": attr, "code": "OLD_EQUALS_NEW"})
            continue
        if attr in seen and seen[attr] != new:
            out.rejected.append({"attribute": attr, "code": "CONFLICTING_VALUES_FOR_ATTRIBUTE"})
            continue
        if attr in seen:
            continue
        seen[attr] = new
        out.changes.append(DraftChange(attr, new, old, ch.evidence.strip()))
    return out


def interpret_text(llm: LLMClient, text: str) -> Interpretation:
    """May raise LLMUnavailable (model down) or InterpretationFailed (model keeps violating the schema)."""
    feedback, last = "", ""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        user = f"User message:\n{text}" + (f"\n\nYour previous output was rejected: {feedback}. Return corrected JSON." if feedback else "")
        try:
            raw = llm.generate_json(system=SYSTEM_PROMPT, user=user, schema=EXTRACTION_SCHEMA)
            extraction = LLMExtraction.model_validate(raw)
        except LLMInvalidOutput as e:
            feedback = last = str(e)
            continue
        except ValidationError as e:
            feedback = last = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:3])
            continue
        result = ground_and_validate(extraction, text)
        result.attempts, result.model = attempt, getattr(llm, "model", None)
        return result
    raise InterpretationFailed(f"model output invalid after {MAX_ATTEMPTS} attempts: {last[:200]}")
