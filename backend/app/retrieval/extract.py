"""Text extraction from approved source documents (plain text, Markdown, HTML, PDF)."""
from __future__ import annotations

import io
import re
from dataclasses import dataclass
from html.parser import HTMLParser

MAX_BYTES = 5 * 1024 * 1024


class ExtractionError(ValueError):
    pass


@dataclass(frozen=True)
class PageSpan:
    page: int
    start: int
    end: int


@dataclass(frozen=True)
class ExtractedDocument:
    text: str
    page_count: int | None
    pages: list[PageSpan] | None
    method: str


class _HTMLText(HTMLParser):
    _BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "table", "ul", "ol"}
    _SKIP = {"script", "style", "noscript", "head"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP:
            self._skip += 1
        elif tag in self._BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self._SKIP:
            self._skip = max(0, self._skip - 1)
        elif tag in self._BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def _normalise(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    text = re.sub(r"[ \t\f\v]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def sniff_media_type(data: bytes, declared: str | None) -> str:
    if data[:5] == b"%PDF-":
        return "application/pdf"
    return (declared or "text/plain").split(";")[0].strip().lower()


def extract_text(data: bytes, media_type: str | None = None) -> ExtractedDocument:
    if len(data) > MAX_BYTES:
        raise ExtractionError(f"document exceeds the {MAX_BYTES // (1024 * 1024)} MB limit")
    if not data:
        raise ExtractionError("document is empty")
    doc = _extract(data, media_type)
    if not doc.text.strip():
        raise ExtractionError("document contains no text")
    return doc


def _extract(data: bytes, media_type: str | None) -> ExtractedDocument:
    mt = sniff_media_type(data, media_type)
    if mt == "application/pdf":
        try:
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted:
                raise ExtractionError("encrypted PDFs are not supported")
            texts = [_normalise(p.extract_text() or "") for p in reader.pages]
        except ExtractionError:
            raise
        except Exception as e:  # pypdf raises many types on malformed input
            raise ExtractionError(f"could not read PDF: {type(e).__name__}") from e
        if not any(texts):
            raise ExtractionError("PDF contains no extractable text (scanned images need OCR, which is not supported)")
        spans, parts, pos = [], [], 0
        for i, t in enumerate(texts, start=1):
            if not t:
                continue
            if parts:
                pos += 2  # "\n\n" separator
            spans.append(PageSpan(i, pos, pos + len(t)))
            parts.append(t)
            pos += len(t)
        return ExtractedDocument("\n\n".join(parts), len(texts), spans, "pypdf")
    if mt in ("text/html", "application/xhtml+xml"):
        p = _HTMLText()
        p.feed(data.decode("utf-8", errors="replace"))
        return ExtractedDocument(_normalise("".join(p.parts)), None, None, "html.parser")
    if mt.startswith("text/") or mt in ("application/json",):
        return ExtractedDocument(_normalise(data.decode("utf-8-sig", errors="replace")), None, None, "text")
    raise ExtractionError(f"unsupported media type '{mt}' (supported: text/plain, text/markdown, text/html, application/pdf)")
