"""Deterministic text utilities used to GROUND model output: a value or date the model reports must be traceable to the
user's own words, otherwise it is discarded. No LLM is involved here."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo

LAKH, CRORE = 100_000, 10_000_000
_MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august", "september",
                                       "october", "november", "december"], start=1)}
_MONTHS.update({k[:3]: v for k, v in list(_MONTHS.items())} | {"sept": 9})
_WORDS = {"a": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
          "twelve": 12, "fifteen": 15, "twenty": 20, "twenty-five": 25, "fifty": 50}
_UNIT_MULT = {"lakh": LAKH, "lakhs": LAKH, "lac": LAKH, "lacs": LAKH, "crore": CRORE, "crores": CRORE, "cr": CRORE,
              "thousand": 1000, "k": 1000}
_UNIT_RE = r"lakhs?|lacs?|crores?|cr|thousand|k"
_NUM = r"\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?"

_DATE_PATTERNS = [
    ("iso", re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")),
    ("dmy_num", re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b")),                      # India: day first
    ("dmy_text", re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?([A-Za-z]{3,9})\.?,?\s+(\d{4})\b")),
    ("mdy_text", re.compile(r"\b([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b")),
]


@dataclass(frozen=True)
class DateMention:
    value: date
    span: tuple[int, int]


def _safe_date(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def extract_explicit_dates(text: str) -> list[DateMention]:
    """Fully specified calendar dates only (day, month AND year). Relative ('last month') and partial dates are ignored,
    because guessing them would invent information."""
    found: dict[tuple[int, int], DateMention] = {}
    for kind, rx in _DATE_PATTERNS:
        for m in rx.finditer(text):
            if any(s < m.end() and m.start() < e for s, e in found):          # overlaps an already-matched date
                continue
            g = m.groups()
            d = None
            if kind == "iso":
                d = _safe_date(int(g[0]), int(g[1]), int(g[2]))
            elif kind == "dmy_num":
                d = _safe_date(int(g[2]), int(g[1]), int(g[0]))
            elif kind == "dmy_text" and g[1].lower() in _MONTHS:
                d = _safe_date(int(g[2]), _MONTHS[g[1].lower()], int(g[0]))
            elif kind == "mdy_text" and g[0].lower() in _MONTHS:
                d = _safe_date(int(g[2]), _MONTHS[g[0].lower()], int(g[1]))
            if d:
                found[m.span()] = DateMention(d, m.span())
    uniq, seen = [], set()
    for mention in sorted(found.values(), key=lambda x: x.span):
        if mention.value not in seen:
            seen.add(mention.value)
            uniq.append(mention)
    return uniq


def date_to_datetime(d: date, *, now: datetime | None = None, timezone_name: str = "Asia/Kolkata") -> datetime:
    """Interpret a date-only mention in the citizen-facing local timezone.

    If the mentioned date is today, use the current instant: the user is reporting
    the event now, and midnight would incorrectly make a same-day event predate a
    profile created earlier today. Other dates are interpreted as local midnight.
    Explicit timestamps continue to be parsed with their supplied timezone.
    """
    now = now or datetime.now(timezone.utc)
    zone = ZoneInfo(timezone_name)
    if now.astimezone(zone).date() == d:
        return now
    return datetime.combine(d, time.min, tzinfo=zone)


def _mask(text: str, spans: list[tuple[int, int]]) -> str:
    chars = list(text)
    for s, e in spans:
        chars[s:e] = " " * (e - s)
    return "".join(chars)


def extract_numbers(text: str) -> set[float]:
    """Every numeric quantity the user wrote, with Indian units expanded (3.5 lakh -> 350000, 2 crore -> 20000000).
    Digits that are part of a calendar date are excluded so a date cannot 'ground' an income."""
    masked = _mask(text, [m.span for m in extract_explicit_dates(text)])
    out: set[float] = set()
    for m in re.finditer(rf"(?<![\w.])({_NUM})(?:\s*({_UNIT_RE})\b)?", masked, flags=re.IGNORECASE):
        base = float(m.group(1).replace(",", ""))
        out.add(base)
        if m.group(2):
            out.add(base * _UNIT_MULT[m.group(2).lower()])
    for m in re.finditer(rf"\b({'|'.join(sorted(map(re.escape, _WORDS), key=len, reverse=True))})\s+({_UNIT_RE})\b", masked, flags=re.IGNORECASE):
        out.add(_WORDS[m.group(1).lower()] * _UNIT_MULT[m.group(2).lower()])
    return out


def number_is_grounded(value: float | int, text: str) -> bool:
    return any(abs(float(value) - n) <= 1e-9 * max(1.0, abs(n)) for n in extract_numbers(text))


def normalise_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().casefold()


def quote_in_text(quote: str, text: str) -> bool:
    """Is the model's `evidence` really a quotation from the user's message?"""
    q = normalise_ws(quote)
    return len(q) >= 2 and q in normalise_ws(text)
