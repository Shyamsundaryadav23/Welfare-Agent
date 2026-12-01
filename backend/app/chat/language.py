"""English / Hindi (Devanagari) detection. Script-based on purpose: it is deterministic, instant and needs no model."""
from __future__ import annotations

import re

from app.chat.intents import normalise

LANGS = ("en", "hi")
_DEVANAGARI = re.compile(r"[\u0900-\u097F]")
_LETTER = re.compile(r"[^\W\d_]", re.UNICODE)

# Explicit requests to switch language ("in simple Hindi", "हिंदी में", "in English", "अंग्रेज़ी में").
_ASK_HI = re.compile(r"(\bin\s+(?:simple\s+|simpler\s+|easy\s+)?hindi\b|\bhindi\s+(?:me|mein|main)\b|\b(?:translate|explain|answer|reply|say)\b.{0,25}\bhindi\b|"
                     r"हिं?दी\s*में|हिन्दी\s*में|(?:आसान|सरल)\s+हिं?दी)", re.IGNORECASE)
_ASK_EN = re.compile(r"(\bin\s+(?:simple\s+|simpler\s+|easy\s+|plain\s+)?english\b|\b(?:translate|explain|answer|reply|say)\b.{0,25}\benglish\b|"
                     r"अंग्रेजी\s*में|इंग्लिश\s*में|(?:आसान|सरल)\s+(?:अंग्रेजी|इंग्लिश))", re.IGNORECASE)
_SIMPLER = re.compile(r"(\bsimpl(?:er|e|y)\b|\beasy\b|\beasier\b|\bplain\b|आसान|सरल|आसानी से)", re.IGNORECASE)


def devanagari_ratio(text: str) -> float:
    letters = _LETTER.findall(text)
    if not letters:
        return 0.0
    return len(_DEVANAGARI.findall(text)) / len(letters)


def detect_language(text: str) -> str:
    """'hi' when the message is substantially Devanagari, otherwise 'en' (Latin-script Hinglish is treated as English)."""
    return "hi" if devanagari_ratio(text) >= 0.3 else "en"


def explicit_language_request(text: str) -> str | None:
    """The language the citizen asked for, if they asked. When both are named, the one introduced by 'in'/'में' last wins."""
    text = normalise(text)
    hi, en = list(_ASK_HI.finditer(text)), list(_ASK_EN.finditer(text))
    if hi and not en:
        return "hi"
    if en and not hi:
        return "en"
    if hi and en:
        return "hi" if hi[-1].start() > en[-1].start() else "en"
    return None


def wants_simpler(text: str) -> bool:
    return bool(_SIMPLER.search(text))


def effective_language(message: str, preferred: str | None) -> tuple[str, str | None]:
    """(language to reply in, new conversation preference). Precedence: explicit request > script of the message > saved preference > en."""
    asked = explicit_language_request(message)
    if asked:
        return asked, asked
    if devanagari_ratio(message) >= 0.3:
        return "hi", preferred
    return (preferred if preferred in LANGS else "en"), preferred


def language_name(lang: str) -> str:
    return "Hindi (Devanagari script)" if lang == "hi" else "English"


def reply_language_ok(text: str, lang: str) -> bool:
    """Did the model actually write in the requested language? (Official names / numbers may stay Latin, so thresholds are loose.)"""
    ratio = devanagari_ratio(text)
    return ratio >= 0.2 if lang == "hi" else ratio <= 0.2
