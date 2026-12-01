"""Deterministic chunking that preserves character offsets and page numbers for citation."""
from __future__ import annotations

from dataclasses import dataclass

from app.retrieval.extract import PageSpan


@dataclass(frozen=True)
class Chunk:
    index: int
    text: str
    char_start: int
    char_end: int
    page_start: int | None = None
    page_end: int | None = None


def chunk_text(text: str, *, max_chars: int = 800, overlap: int = 100, spans: list[PageSpan] | None = None) -> list[Chunk]:
    """Split `text` into <= max_chars windows, preferring paragraph/sentence boundaries, with `overlap` characters of
    context carried over. `text[c.char_start:c.char_end] == c.text` always holds.
    With page `spans`, chunks NEVER cross a page boundary, so every citation names exactly one page."""
    if max_chars < 50 or not 0 <= overlap < max_chars // 2:
        raise ValueError("invalid chunking parameters")
    if spans:
        out: list[Chunk] = []
        for sp in spans:
            for c in _chunk_window(text, sp.start, sp.end, max_chars, overlap):
                out.append(Chunk(len(out), c.text, c.char_start, c.char_end, sp.page, sp.page))
        return out
    return _chunk_window(text, 0, len(text), max_chars, overlap)


def _chunk_window(text: str, lo: int, hi: int, max_chars: int, overlap: int) -> list[Chunk]:
    pos, chunks = lo, []
    while pos < hi:
        end = min(pos + max_chars, hi)
        if end < hi:
            window = text[pos:end]
            floor = int(max_chars * 0.4)
            cut = max(window.rfind("\n\n"), window.rfind(". "), window.rfind("? "), window.rfind("! "), window.rfind("\n"))
            if cut >= floor:
                end = pos + cut + 1
            else:
                ws = window.rfind(" ")
                if ws >= floor:
                    end = pos + ws
        raw = text[pos:end]
        lead = len(raw) - len(raw.lstrip())
        s, e = pos + lead, pos + len(raw.rstrip())
        if e > s:
            chunks.append(Chunk(len(chunks), text[s:e], s, e))
        if end >= hi:
            break
        nxt = end - overlap
        if nxt > pos:  # start the next window on a word boundary inside the overlap region
            sp = text.find(" ", nxt, end)
            nxt = sp + 1 if sp != -1 else nxt
        pos = max(nxt, pos + 1)
    return chunks


def chunk_faq_text(
    text: str,
    *,
    max_chars: int = 800,
    overlap: int = 100,
) -> list[Chunk]:
    """
    Chunk an FAQ document by question boundaries.

    Each identifiable question is grouped with the text preceding
    the next question. Long FAQ sections are split using the existing
    generic windowing algorithm.

    All character offsets refer to the original document.
    """
    if max_chars < 50 or not 0 <= overlap < max_chars // 2:
        raise ValueError("invalid chunking parameters")

    if not text.strip():
        return []

    question_starts: list[int] = []
    offset = 0

    for line in text.splitlines(keepends=True):
        visible = line.rstrip("\r\n")
        stripped = visible.strip()

        if len(stripped) >= 12 and stripped.endswith(("?", "？")):
            leading = len(visible) - len(visible.lstrip())
            question_starts.append(offset + leading)

        offset += len(line)

    # Without sufficient FAQ structure, preserve generic behavior.
    if len(question_starts) < 2:
        return chunk_text(text, max_chars=max_chars, overlap=overlap)

    segments: list[tuple[int, int]] = []

    # Preserve any introductory content before the first question.
    if question_starts[0] > 0:
        segments.append((0, question_starts[0]))

    # Each question owns the text up to the next question.
    for i, start in enumerate(question_starts):
        end = (
            question_starts[i + 1]
            if i + 1 < len(question_starts)
            else len(text)
        )
        segments.append((start, end))

    chunks: list[Chunk] = []

    for lo, hi in segments:
        if lo >= hi:
            continue

        pieces = _chunk_window(
            text,
            lo,
            hi,
            max_chars,
            overlap,
        )

        for piece in pieces:
            chunks.append(
                Chunk(
                    index=len(chunks),
                    text=piece.text,
                    char_start=piece.char_start,
                    char_end=piece.char_end,
                    page_start=None,
                    page_end=None,
                )
            )

    return chunks
