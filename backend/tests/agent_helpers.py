"""Test doubles for the language model. These are used by AUTOMATED tests only; live-model tests live in test_live_llm.py."""
from __future__ import annotations

from typing import Any, Callable

from app.agents.llm import LLMHealth, LLMInvalidOutput, LLMUnavailable


class FakeLLM:
    """Scripted model. `responses` is a list of dicts / exceptions consumed in order (the last one repeats)."""

    model = "fake-model"

    def __init__(self, *responses: Any, on_call: Callable[[str, str], None] | None = None):
        self.responses, self.calls, self.on_call = list(responses), [], on_call

    def generate_json(self, *, system: str, user: str, schema: dict) -> dict:
        self.calls.append({"system": system, "user": user, "schema": schema})
        if self.on_call:
            self.on_call(system, user)
        r = self.responses[min(len(self.calls) - 1, len(self.responses) - 1)]
        if isinstance(r, Exception):
            raise r
        return r

    def health(self) -> LLMHealth:
        return LLMHealth(True, True, self.model, True, "ready")


class ExplodingLLM(FakeLLM):
    """Fails the test if the model is called at all (used to prove deterministic paths make no LLM calls)."""

    def generate_json(self, **kw):
        raise AssertionError("the language model must not be called on this path")


UNAVAILABLE = LLMUnavailable("CONNECTION", "Cannot connect to the local language model service")
BAD_JSON = LLMInvalidOutput("model did not return valid JSON")


def make_pdf(pages: list[str]) -> bytes:
    """Smallest valid multi-page text PDF (Helvetica), written by hand so tests need no PDF-authoring dependency."""
    objs: list[bytes] = []
    n = len(pages)
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(n))
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode())
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    for i, text in enumerate(pages):
        esc = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = f"BT /F1 12 Tf 72 720 Td ({esc}) Tj ET".encode() if text else b""
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {5 + 2 * i} 0 R "
                    f"/Resources << /Font << /F1 3 0 R >> >> >>".encode())
        objs.append(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream")
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    return bytes(out)
