"""Evidence-grounded explanations built ONLY from structured evaluation records (no free-form generation).

Every number, rule version, status and source in the text is copied from the records passed in, so the text
can be checked mechanically against them (see tests/test_explanation.py).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.core.attributes import ATTRIBUTES

OP_PHRASE = {"eq": "equal to", "ne": "not equal to", "lt": "less than", "lte": "at most", "gt": "more than",
             "gte": "at least", "in": "one of", "not_in": "none of", "between": "between", "contains": "to include"}
OUTCOME_PHRASE = {"PASSED": "passed", "FAILED": "failed", "UNKNOWN": "could not be determined"}
REASON_TEXT = {
    "MISSING_VALUE": "the value is not recorded", "INVALID_VALUE": "the recorded value has an invalid type",
    "UNKNOWN_ATTRIBUTE": "the rule uses an unsupported attribute", "UNSUPPORTED_OPERATOR": "the operator is not supported for this attribute type",
    "INVALID_OPERAND": "the rule's expected value is malformed", "RULE_TYPE_MISMATCH": "the rule's expected value does not fit the attribute type",
    "UNIT_MISMATCH": "the rule's unit does not match the attribute's unit",
    "CONDITION_NOT_VALID_AT_DATE": "the condition was not valid on the evaluation date",
    "EMPTY_GROUP": "a rule group has no conditions", "INVALID_NOT_ARITY": "a NOT group does not have exactly one child",
    "NO_RULE": "no rule is recorded for this scheme", "RULE_UNAPPROVED": "the rule has not been approved",
    "RULE_CONFLICT": "the rule is marked as conflicting", "CONDITION_UNAPPROVED": "a rule condition has not been approved",
    "CONDITION_CONFLICT": "a rule condition is marked as conflicting",
}
TRANSITION_PHRASE = {
    "NEWLY_ELIGIBLE": "became eligible (not eligible at T1, eligible at T2)",
    "NO_LONGER_ELIGIBLE": "is no longer eligible (eligible at T1, not eligible at T2)",
    "REMAINED_ELIGIBLE": "remained eligible",
    "REMAINED_NOT_ELIGIBLE": "remained not eligible",
    "RESOLVED_TO_ELIGIBLE": "was undetermined at T1 and is now established as eligible (uncertainty resolved; this is not a proven change in circumstances)",
    "RESOLVED_TO_NOT_ELIGIBLE": "was undetermined at T1 and is now established as not eligible (uncertainty resolved)",
    "BECAME_UNKNOWN": "can no longer be determined (previously established, now undetermined)",
    "REMAINED_UNKNOWN": "remained undetermined",
    "OTHER_STATUS_CHANGE": "changed status (no standard transition category applies)",
}


def _indian_group(n: int) -> str:
    s = str(abs(n))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts + [tail])
    return ("-" if n < 0 else "") + s


def format_value(value: Any, unit: str | None = None) -> str:
    if value is None:
        return "not recorded"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (int, float)):
        num = int(value) if float(value).is_integer() else value
        if isinstance(num, int):
            txt = _indian_group(num)
        else:
            whole, frac = f"{num:.2f}".split(".")
            txt = f"{_indian_group(int(whole))}.{frac}"
        if unit == "INR/year":
            return f"₹{txt}"
        return {"years": f"{txt} years", "%": f"{txt}%", "persons": f"{txt} persons"}.get(unit or "", txt)
    if isinstance(value, list):
        return ", ".join(format_value(v, unit) for v in value) if value else "none"
    return str(value)


def describe_condition(attribute: str, operator: str, expected: Any, unit: str | None) -> str:
    label = ATTRIBUTES.get(attribute, {}).get("label", attribute)
    if operator == "between":
        return f"{label} to be between {format_value(expected[0], unit)} and {format_value(expected[1], unit)} (inclusive)"
    if operator in ("in", "not_in"):
        return f"{label} to be {OP_PHRASE[operator]}: {format_value(expected, unit)}"
    if operator == "contains":
        return f"{label} to include {format_value(expected, unit)}"
    return f"{label} to be {OP_PHRASE.get(operator, operator)} {format_value(expected, unit)}"


@dataclass
class Explanation:
    text: str
    evidence: list[dict]
    summary: dict


def _cond_for(ev: dict | None, attribute: str) -> list[dict]:
    return [c for c in (ev or {}).get("conditions", []) if c["attribute"] == attribute]


def _uncertainty_reasons(ev: dict) -> list[str]:
    out = []
    for rc in ev.get("reason_codes", []):
        code = rc["code"]
        if code in REASON_TEXT:
            attr = rc.get("attribute")
            label = ATTRIBUTES.get(attr, {}).get("label", attr) if attr else None
            out.append(f"{REASON_TEXT[code]}" + (f" ({label})" if label else ""))
    return list(dict.fromkeys(out))


def explain_transition(*, scheme_name: str, scheme_code: str, transition_type: str, from_eval: dict | None,
                       to_eval: dict, changes: dict[str, dict], from_state: dict | None, to_state: dict,
                       sources: dict[str, dict] | None = None) -> Explanation:
    """Build the explanation text and an evidence list from structured records only."""
    lines: list[str] = []
    f_ver = from_state["version"] if from_state else None
    lines.append(f"{scheme_name} ({scheme_code}) {TRANSITION_PHRASE[transition_type]}.")
    lines.append(f"T1 is state version {f_ver}" + (f" (effective {from_state['valid_from'][:10]})" if from_state else " (no earlier state)")
                 + f"; T2 is state version {to_state['version']} (effective {to_state['valid_from'][:10]}).")

    used_attrs: set[str] = set()
    for attr, ch in changes.items():
        unit = ATTRIBUTES.get(attr, {}).get("unit")
        label = ATTRIBUTES.get(attr, {}).get("label", attr)
        t1_conds, t2_conds = _cond_for(from_eval, attr), _cond_for(to_eval, attr)
        lines.append(f"The recorded {label} changed from {format_value(ch['old'], unit)} to {format_value(ch['new'], unit)}.")
        if not t1_conds and not t2_conds:
            lines.append(f"The rule evaluated for this scheme does not use {label}, so this change did not affect its conditions.")
            continue
        used_attrs.add(attr)
        for c2 in t2_conds:
            ver2 = to_eval.get("rule_version")
            st2 = to_eval.get("rule_status")
            c1 = next((c for c in t1_conds if c["operator"] == c2["operator"] and c["expected"] == c2["expected"]), None)
            req = describe_condition(attr, c2["operator"], c2["expected"], c2["unit"])
            o2 = OUTCOME_PHRASE[c2["outcome"]]
            if c1 is not None:
                o1 = OUTCOME_PHRASE[c1["outcome"]]
                lines.append(f"The {st2} rule (version {ver2}) requires {req}. This condition {o1} for T1 and {o2} for T2.")
            else:
                lines.append(f"The {st2} rule (version {ver2}) requires {req}. This condition {o2} for T2"
                             + (f"; at T1 the applicable rule version was {from_eval['rule_version']} and used different criteria."
                                if from_eval and from_eval.get("rule_version") not in (None, ver2) else "."))
            if c2["outcome"] == "UNKNOWN":
                lines.append(f"It could not be determined because {REASON_TEXT.get(c2['reason_code'], c2['reason_code'])}.")

    # Overall status and uncertainty
    f_stat = from_eval["status"] if from_eval else "none"
    lines.append(f"Overall result: {f_stat} at T1, {to_eval['status']} at T2"
                 + (f" (rule version {to_eval['rule_version']}, status {to_eval['rule_status']})." if to_eval.get("rule_version") else " (no applicable rule)."))
    if to_eval["status"] == "ELIGIBLE":
        others = [c for c in to_eval["conditions"] if c["attribute"] not in used_attrs and c["outcome"] == "PASSED"]
        if others:
            lines.append("The remaining mandatory conditions were also satisfied at T2: "
                         + "; ".join(describe_condition(c["attribute"], c["operator"], c["expected"], c["unit"]) for c in others) + ".")
    if to_eval["status"] == "UNKNOWN" or not to_eval.get("authoritative", False):
        why = _uncertainty_reasons(to_eval)
        prov = to_eval.get("provisional_status")
        extra = f" The condition logic alone would give {prov}, but that is provisional." if prov and prov != "UNKNOWN" and not to_eval.get("authoritative") else ""
        lines.append("The overall eligibility result is uncertain" + (": " + "; ".join(why) if why else "") + "." + extra)

    # Sources
    evidence: list[dict] = []
    for s in to_eval.get("sources", []):
        evidence.append({**s, "role": "supports_rule_condition"})
        enrich = (sources or {}).get(s.get("source_id") or "", {})
        passage = enrich.get("supporting_passage")
        lines.append(f"Source: {s.get('url') or 'unspecified'} (verification status: {s.get('verification_status')}"
                     + (")." if s.get("has_supporting_passage") else "; no supporting passage is stored)."))
        if passage:
            evidence[-1]["supporting_passage"] = passage[:1000]
    if not to_eval.get("sources"):
        lines.append("No source reference is recorded for the conditions used in this result.")

    summary = {"transition_type": transition_type, "from_status": f_stat, "to_status": to_eval["status"],
               "from_rule_version": from_eval.get("rule_version") if from_eval else None,
               "to_rule_version": to_eval.get("rule_version"), "authoritative": to_eval.get("authoritative", False)}
    return Explanation(text=" ".join(lines), evidence=evidence, summary=summary)
